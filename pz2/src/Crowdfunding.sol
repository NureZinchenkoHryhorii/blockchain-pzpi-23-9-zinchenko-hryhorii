// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {ICreatorRegistry} from "./interfaces/ICreatorRegistry.sol";
import {IRewardToken} from "./interfaces/IRewardToken.sol";

/// @notice Deadline-based crowdfunding with independently claimable payments.
contract Crowdfunding is AccessControl, Pausable, ReentrancyGuard {
    enum Status {
        Unset,
        Active,
        Successful,
        Failed,
        Paid
    }

    struct Campaign {
        address creator;
        uint64 deadline;
        Status status;
        uint256 goal;
        uint256 raised;
        string title;
        string description;
    }

    struct Contribution {
        uint248 amount;
        bool rewardClaimed;
    }

    /// @notice Role allowed to suspend and resume critical operations.
    bytes32 public constant PAUSER_ROLE = keccak256("PAUSER_ROLE");
    /// @notice Maximum page size, in records.
    uint256 public constant MAX_PAGE = 50;
    /// @notice Address of the creator registry.
    ICreatorRegistry public immutable registry;
    /// @notice Address of the ERC-20 rewards contract.
    IRewardToken public immutable rewardToken;
    /// @notice Number of campaigns, and next campaign identifier.
    uint256 public campaignCount;
    /// @notice Total ETH committed to campaigns and still payable, in wei.
    uint256 public totalEscrow;
    mapping(uint256 id => Campaign) private campaigns;
    mapping(uint256 id => mapping(address contributor => Contribution)) private contributions;

    error InvalidConfiguration();
    error NotCreator();
    error InvalidText();
    error InvalidGoal();
    error InvalidDeadline();
    error UnknownCampaign(uint256 id);
    error WrongStatus(Status actual);
    error DeadlineReached();
    error DeadlinePending();
    error ZeroContribution();
    error ContributionTooLarge();
    error NotCampaignOwner();
    error NothingToClaim();
    error RewardAlreadyClaimed();
    error TransferFailed();
    error InvalidPage();

    event CampaignCreated(
        uint256 indexed id, address indexed creator, uint256 goal, uint64 deadline, string title
    );
    event Contributed(uint256 indexed id, address indexed contributor, uint256 amount);
    event CampaignFinalized(uint256 indexed id, Status status, uint256 raised);
    event FundsWithdrawn(uint256 indexed id, address indexed creator, uint256 amount);
    event RefundClaimed(uint256 indexed id, address indexed contributor, uint256 amount);
    event RewardClaimed(uint256 indexed id, address indexed contributor, uint256 amount);

    /// @notice Sets immutable external dependencies and assigns administrator and pauser roles.
    constructor(address admin, ICreatorRegistry registry_, IRewardToken rewardToken_) {
        if (admin == address(0) || address(registry_).code.length == 0 || address(rewardToken_).code.length == 0) {
            revert InvalidConfiguration();
        }
        registry = registry_;
        rewardToken = rewardToken_;
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(PAUSER_ROLE, admin);
    }

    /// @notice Creates an active campaign with an exclusive contribution deadline.
    /// @return id Zero-based identifier of the newly created campaign.
    function createCampaign(string calldata title, string calldata description, uint256 goal, uint64 deadline)
        external
        whenNotPaused
        returns (uint256 id)
    {
        if (!registry.isCreator(msg.sender)) revert NotCreator();
        if (bytes(title).length == 0 || bytes(title).length > 80) revert InvalidText();
        if (bytes(description).length == 0 || bytes(description).length > 512) revert InvalidText();
        if (goal == 0) revert InvalidGoal();
        if (deadline <= block.timestamp) revert InvalidDeadline();

        id = campaignCount++;
        Campaign storage campaign = campaigns[id];
        campaign.creator = msg.sender;
        campaign.deadline = deadline;
        campaign.status = Status.Active;
        campaign.goal = goal;
        campaign.title = title;
        campaign.description = description;
        emit CampaignCreated(id, msg.sender, goal, deadline, title);
    }

    /// @notice Escrows a positive contribution for an active campaign before its deadline.
    function contribute(uint256 id) external payable whenNotPaused {
        Campaign storage campaign = _campaign(id);
        if (campaign.status != Status.Active) revert WrongStatus(campaign.status);
        if (block.timestamp >= campaign.deadline) revert DeadlineReached();
        if (msg.value == 0) revert ZeroContribution();
        Contribution storage payment = contributions[id][msg.sender];
        uint256 next = uint256(payment.amount) + msg.value;
        if (next > type(uint248).max) revert ContributionTooLarge();

        payment.amount = uint248(next);
        campaign.raised += msg.value;
        totalEscrow += msg.value;
        emit Contributed(id, msg.sender, msg.value);
    }

    /// @notice Permanently determines the outcome at or after the deadline.
    function finalize(uint256 id) external {
        Campaign storage campaign = _campaign(id);
        if (campaign.status != Status.Active) revert WrongStatus(campaign.status);
        if (block.timestamp < campaign.deadline) revert DeadlinePending();
        campaign.status = campaign.raised >= campaign.goal ? Status.Successful : Status.Failed;
        emit CampaignFinalized(id, campaign.status, campaign.raised);
    }

    /// @notice Lets the creator withdraw a successful campaign's escrow exactly once.
    function withdraw(uint256 id) external whenNotPaused nonReentrant {
        Campaign storage campaign = _campaign(id);
        if (msg.sender != campaign.creator) revert NotCampaignOwner();
        if (campaign.status != Status.Successful) revert WrongStatus(campaign.status);

        uint256 amount = campaign.raised;
        campaign.status = Status.Paid;
        totalEscrow -= amount;
        emit FundsWithdrawn(id, msg.sender, amount);
        _sendEth(msg.sender, amount);
    }

    /// @notice Lets a contributor pull their own failed campaign payment.
    function refund(uint256 id) public whenNotPaused nonReentrant {
        Campaign storage campaign = _campaign(id);
        if (campaign.status != Status.Failed) revert WrongStatus(campaign.status);
        Contribution storage payment = contributions[id][msg.sender];
        uint256 amount = payment.amount;
        if (amount == 0) revert NothingToClaim();

        payment.amount = 0;
        totalEscrow -= amount;
        emit RefundClaimed(id, msg.sender, amount);
        _sendEth(msg.sender, amount);
    }

    /// @notice Issues one CFW base unit per wei contributed to a successful campaign.
    function claimReward(uint256 id) external whenNotPaused nonReentrant {
        Status status = _campaign(id).status;
        if (status != Status.Successful && status != Status.Paid) revert WrongStatus(status);
        Contribution storage payment = contributions[id][msg.sender];
        if (payment.amount == 0) revert NothingToClaim();
        if (payment.rewardClaimed) revert RewardAlreadyClaimed();

        payment.rewardClaimed = true;
        emit RewardClaimed(id, msg.sender, payment.amount);
        rewardToken.mint(msg.sender, payment.amount);
    }

    /// @notice Suspends creating, contributing and claiming.
    function pause() external onlyRole(PAUSER_ROLE) {
        _pause();
    }

    /// @notice Resumes the operations suspended by pause.
    function unpause() external onlyRole(PAUSER_ROLE) {
        _unpause();
    }

    /// @notice Reads a single campaign by identifier.
    function getCampaign(uint256 id) external view returns (Campaign memory) {
        return _campaign(id);
    }

    /// @notice Reads up to 50 sequential campaigns and the current total.
    function getCampaignPage(uint256 offset, uint256 limit)
        external
        view
        returns (Campaign[] memory items, uint256 total)
    {
        total = campaignCount;
        if (offset > total || limit == 0 || limit > MAX_PAGE) revert InvalidPage();
        uint256 remaining = total - offset;
        uint256 size = remaining < limit ? remaining : limit;
        items = new Campaign[](size);
        for (uint256 i; i < size; ++i) {
            items[i] = campaigns[offset + i];
        }
    }

    /// @notice Reads a contributor's amount and reward status for the campaign.
    function contributionOf(uint256 id, address account) external view returns (uint256 amount, bool rewardClaimed) {
        _campaign(id);
        Contribution storage payment = contributions[id][account];
        return (payment.amount, payment.rewardClaimed);
    }

    function _campaign(uint256 id) private view returns (Campaign storage campaign) {
        if (id >= campaignCount) revert UnknownCampaign(id);
        return campaigns[id];
    }

    function _sendEth(address recipient, uint256 amount) private {
        (bool success,) = payable(recipient).call{value: amount}("");
        if (!success) revert TransferFailed();
    }
}

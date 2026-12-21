// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {ICreatorRegistry} from "../src/interfaces/ICreatorRegistry.sol";
import {IRewardToken} from "../src/interfaces/IRewardToken.sol";
import {CreatorRegistry} from "../src/CreatorRegistry.sol";
import {RewardToken} from "../src/RewardToken.sol";
import {Crowdfunding} from "../src/Crowdfunding.sol";

/// @dev Verifies the production entry rejects an already-held guard.
contract GuardProbe is Crowdfunding {
    constructor(address admin, ICreatorRegistry registry_, IRewardToken token_)
        Crowdfunding(admin, registry_, token_)
    {}

    function refundWhileLocked(uint256 id) external nonReentrant {
        refund(id);
    }
}

/// @dev Recipient that declines ETH to check atomic rollback and individual claims.
contract RejectsEth {
    error Declined();

    function donate(Crowdfunding target, uint256 id) external payable {
        target.contribute{value: msg.value}(id);
    }

    function claim(Crowdfunding target, uint256 id) external {
        target.refund(id);
    }

    function create(Crowdfunding target, uint64 deadline) external returns (uint256) {
        return target.createCampaign("Title", "Description", 1 ether, deadline);
    }

    function withdraw(Crowdfunding target, uint256 id) external {
        target.withdraw(id);
    }

    receive() external payable {
        revert Declined();
    }
}

contract CrowdfundingTest is Test {
    CreatorRegistry internal registry;
    RewardToken internal token;
    Crowdfunding internal crowd;
    address internal creator = makeAddr("creator");
    address internal alice = makeAddr("alice");
    address internal bob = makeAddr("bob");
    uint64 internal deadline;

    function setUp() public {
        vm.warp(1000);
        deadline = 1100;
        registry = new CreatorRegistry(address(this));
        token = new RewardToken(address(this));
        crowd = new Crowdfunding(address(this), registry, token);
        token.grantRole(token.MINTER_ROLE(), address(crowd));
        registry.setCreator(creator, true);
        vm.deal(alice, 20 ether);
        vm.deal(bob, 20 ether);
        vm.deal(address(this), 20 ether);
    }

    function create(uint256 goal) internal returns (uint256) {
        vm.prank(creator);
        return crowd.createCampaign("Title", "Description", goal, deadline);
    }

    function donate(uint256 id, address account, uint256 amount) internal {
        vm.prank(account);
        crowd.contribute{value: amount}(id);
    }

    function state(uint256 id) internal view returns (uint256) {
        return uint256(crowd.getCampaign(id).status);
    }

    function testConfigurationAndRoles() public view {
        assertEq(address(crowd.registry()), address(registry));
        assertEq(address(crowd.rewardToken()), address(token));
        assertTrue(registry.isCreator(creator));
        assertFalse(registry.isCreator(alice));
        assertTrue(token.hasRole(token.MINTER_ROLE(), address(crowd)));
        assertEq(token.totalSupply(), 0);
        assertEq(token.symbol(), "CFW");
    }

    function testRejectZeroRegistryAdmin() public {
        vm.expectRevert(CreatorRegistry.ZeroAccount.selector);
        new CreatorRegistry(address(0));
    }

    function testRejectZeroTokenAdmin() public {
        vm.expectRevert(RewardToken.ZeroAdmin.selector);
        new RewardToken(address(0));
    }

    function testRejectConfigurationWithoutAdmin() public {
        vm.expectRevert(Crowdfunding.InvalidConfiguration.selector);
        new Crowdfunding(address(0), registry, token);
    }

    function testRejectConfigurationWithoutRegistry() public {
        vm.expectRevert(Crowdfunding.InvalidConfiguration.selector);
        new Crowdfunding(address(this), ICreatorRegistry(alice), token);
    }

    function testRejectConfigurationWithoutToken() public {
        vm.expectRevert(Crowdfunding.InvalidConfiguration.selector);
        new Crowdfunding(address(this), registry, IRewardToken(alice));
    }

    function testRoleChangesEmitAndApply() public {
        vm.expectEmit(true, true, true, false, address(registry));
        emit IAccessControl.RoleGranted(registry.CREATOR_ROLE(), alice, address(this));
        registry.setCreator(alice, true);
        assertTrue(registry.isCreator(alice));
        vm.expectEmit(true, true, true, false, address(registry));
        emit IAccessControl.RoleRevoked(registry.CREATOR_ROLE(), alice, address(this));
        registry.setCreator(alice, false);
        assertFalse(registry.isCreator(alice));
    }

    function testRegistryRejectsZeroCreator() public {
        vm.expectRevert(CreatorRegistry.ZeroAccount.selector);
        registry.setCreator(address(0), true);
    }

    function testNonAdminCannotRegisterCreator() public {
        vm.expectRevert(abi.encodeWithSelector(
            IAccessControl.AccessControlUnauthorizedAccount.selector, alice, bytes32(0)
        ));
        vm.prank(alice);
        registry.setCreator(bob, true);
    }

    function testOnlyRegisteredCreatorCanCreate() public {
        vm.expectRevert(Crowdfunding.NotCreator.selector);
        vm.prank(alice);
        crowd.createCampaign("Title", "Description", 1, deadline);
    }

    function testCreateStoresFieldsAndEmits() public {
        vm.expectEmit(true, true, false, true, address(crowd));
        emit Crowdfunding.CampaignCreated(0, creator, 1 ether, deadline, "Title");
        uint256 id = create(1 ether);
        Crowdfunding.Campaign memory campaign = crowd.getCampaign(id);
        assertEq(id, 0);
        assertEq(campaign.creator, creator);
        assertEq(campaign.deadline, deadline);
        assertEq(campaign.goal, 1 ether);
        assertEq(campaign.raised, 0);
        assertEq(campaign.title, "Title");
        assertEq(campaign.description, "Description");
        assertEq(state(id), uint256(Crowdfunding.Status.Active));
    }

    function testRejectInvalidTitleLengths() public {
        vm.startPrank(creator);
        vm.expectRevert(Crowdfunding.InvalidText.selector);
        crowd.createCampaign("", "Description", 1, deadline);
        vm.expectRevert(Crowdfunding.InvalidText.selector);
        crowd.createCampaign(string(new bytes(81)), "Description", 1, deadline);
        vm.stopPrank();
    }

    function testRejectInvalidDescriptionLengths() public {
        vm.startPrank(creator);
        vm.expectRevert(Crowdfunding.InvalidText.selector);
        crowd.createCampaign("Title", "", 1, deadline);
        vm.expectRevert(Crowdfunding.InvalidText.selector);
        crowd.createCampaign("Title", string(new bytes(513)), 1, deadline);
        vm.stopPrank();
    }

    function testAcceptMaximumTextSizes() public {
        vm.prank(creator);
        uint256 id = crowd.createCampaign(string(new bytes(80)), string(new bytes(512)), 1, deadline);
        assertEq(bytes(crowd.getCampaign(id).description).length, 512);
    }

    function testRejectZeroGoal() public {
        vm.expectRevert(Crowdfunding.InvalidGoal.selector);
        create(0);
    }

    function testRejectDeadlineNowOrInPast() public {
        vm.startPrank(creator);
        vm.expectRevert(Crowdfunding.InvalidDeadline.selector);
        crowd.createCampaign("Title", "Description", 1, 1000);
        vm.expectRevert(Crowdfunding.InvalidDeadline.selector);
        crowd.createCampaign("Title", "Description", 1, 999);
        vm.stopPrank();
    }

    function testReadRejectsUnknownCampaign() public {
        vm.expectRevert(abi.encodeWithSelector(Crowdfunding.UnknownCampaign.selector, 0));
        crowd.getCampaign(0);
        vm.expectRevert(abi.encodeWithSelector(Crowdfunding.UnknownCampaign.selector, 0));
        crowd.contributionOf(0, alice);
    }

    function testContributeAggregatesPerAccountAndEmits() public {
        uint256 id = create(3 ether);
        vm.expectEmit(true, true, false, true, address(crowd));
        emit Crowdfunding.Contributed(id, alice, 1 ether);
        donate(id, alice, 1 ether);
        donate(id, alice, 0.5 ether);
        donate(id, bob, 0.25 ether);
        (uint256 amount, bool claimed) = crowd.contributionOf(id, alice);
        assertEq(amount, 1.5 ether);
        assertFalse(claimed);
        assertEq(crowd.totalEscrow(), 1.75 ether);
        assertEq(crowd.getCampaign(id).raised, 1.75 ether);
    }

    function testRejectZeroContribution() public {
        uint256 id = create(1 ether);
        vm.expectRevert(Crowdfunding.ZeroContribution.selector);
        donate(id, alice, 0);
    }

    function testRejectContributionAboveRepresentableAmount() public {
        uint256 id = create(1 ether);
        uint256 tooLarge = uint256(type(uint248).max) + 1;
        vm.deal(alice, tooLarge);
        vm.expectRevert(Crowdfunding.ContributionTooLarge.selector);
        donate(id, alice, tooLarge);
    }

    function testDeadlineBoundaryAndEarlyFinalize() public {
        uint256 id = create(1 ether);
        vm.warp(deadline - 1);
        donate(id, alice, 1 ether);
        vm.expectRevert(Crowdfunding.DeadlinePending.selector);
        crowd.finalize(id);
        vm.warp(deadline);
        vm.expectRevert(Crowdfunding.DeadlineReached.selector);
        donate(id, alice, 1 ether);
        crowd.finalize(id);
        assertEq(state(id), uint256(Crowdfunding.Status.Successful));
    }

    function testPermissionlessFinalizeAfterDeadlineEmits() public {
        uint256 id = create(1 ether);
        donate(id, alice, 2 ether);
        vm.warp(deadline + 1);
        vm.expectEmit(true, false, false, true, address(crowd));
        emit Crowdfunding.CampaignFinalized(id, Crowdfunding.Status.Successful, 2 ether);
        vm.prank(bob);
        crowd.finalize(id);
        vm.expectRevert(abi.encodeWithSelector(Crowdfunding.WrongStatus.selector, Crowdfunding.Status.Successful));
        crowd.finalize(id);
        vm.expectRevert(abi.encodeWithSelector(Crowdfunding.WrongStatus.selector, Crowdfunding.Status.Successful));
        donate(id, bob, 1 ether);
    }

    function testFinalizeEmptyCampaignAsFailed() public {
        uint256 id = create(1 ether);
        vm.warp(deadline);
        crowd.finalize(id);
        assertEq(state(id), uint256(Crowdfunding.Status.Failed));
    }

    function testWithdrawPaysCreatorOnceAndEmits() public {
        uint256 id = create(1 ether);
        donate(id, alice, 1 ether);
        vm.warp(deadline);
        crowd.finalize(id);
        uint256 beforeBalance = creator.balance;
        vm.expectEmit(true, true, false, true, address(crowd));
        emit Crowdfunding.FundsWithdrawn(id, creator, 1 ether);
        vm.prank(creator);
        crowd.withdraw(id);
        assertEq(creator.balance - beforeBalance, 1 ether);
        assertEq(crowd.totalEscrow(), 0);
        assertEq(state(id), uint256(Crowdfunding.Status.Paid));
        vm.expectRevert(abi.encodeWithSelector(Crowdfunding.WrongStatus.selector, Crowdfunding.Status.Paid));
        vm.prank(creator);
        crowd.withdraw(id);
    }

    function testOnlyCreatorCanWithdrawAndOnlyAfterSuccess() public {
        uint256 id = create(1 ether);
        vm.expectRevert(Crowdfunding.NotCampaignOwner.selector);
        vm.prank(alice);
        crowd.withdraw(id);
        vm.expectRevert(abi.encodeWithSelector(Crowdfunding.WrongStatus.selector, Crowdfunding.Status.Active));
        vm.prank(creator);
        crowd.withdraw(id);
    }

    function testRefundIsIndividualAndSingleUse() public {
        uint256 id = create(3 ether);
        donate(id, alice, 1 ether);
        donate(id, bob, 1 ether);
        vm.warp(deadline);
        crowd.finalize(id);
        uint256 beforeBalance = alice.balance;
        vm.expectEmit(true, true, false, true, address(crowd));
        emit Crowdfunding.RefundClaimed(id, alice, 1 ether);
        vm.prank(alice);
        crowd.refund(id);
        assertEq(alice.balance, beforeBalance + 1 ether);
        assertEq(crowd.totalEscrow(), 1 ether);
        (uint256 remaining,) = crowd.contributionOf(id, bob);
        assertEq(remaining, 1 ether);
        vm.expectRevert(Crowdfunding.NothingToClaim.selector);
        vm.prank(alice);
        crowd.refund(id);
        vm.prank(bob);
        crowd.refund(id);
        assertEq(crowd.totalEscrow(), 0);
    }

    function testRefundCannotBeClaimedOnSuccessfulCampaign() public {
        uint256 id = create(1 ether);
        donate(id, alice, 1 ether);
        vm.warp(deadline);
        crowd.finalize(id);
        vm.expectRevert(abi.encodeWithSelector(Crowdfunding.WrongStatus.selector, Crowdfunding.Status.Successful));
        vm.prank(alice);
        crowd.refund(id);
    }

    function testRefundFailureRollsBackAndDoesNotBlockAnotherContributor() public {
        RejectsEth receiver = new RejectsEth();
        uint256 id = create(3 ether);
        receiver.donate{value: 1 ether}(crowd, id);
        donate(id, alice, 1 ether);
        vm.warp(deadline);
        crowd.finalize(id);
        vm.expectRevert(Crowdfunding.TransferFailed.selector);
        receiver.claim(crowd, id);
        (uint256 beforeAmount,) = crowd.contributionOf(id, address(receiver));
        assertEq(beforeAmount, 1 ether);
        assertEq(crowd.totalEscrow(), 2 ether);
        vm.prank(alice);
        crowd.refund(id);
        assertEq(crowd.totalEscrow(), 1 ether);
    }

    function testWithdrawalFailurePreservesCampaignAndLiability() public {
        RejectsEth receiver = new RejectsEth();
        registry.setCreator(address(receiver), true);
        uint256 id = receiver.create(crowd, deadline);
        donate(id, alice, 1 ether);
        vm.warp(deadline);
        crowd.finalize(id);
        vm.expectRevert(Crowdfunding.TransferFailed.selector);
        receiver.withdraw(crowd, id);
        assertEq(state(id), uint256(Crowdfunding.Status.Successful));
        assertEq(crowd.totalEscrow(), 1 ether);
    }

    function testGuardedRefundRejectsNestedEntryWithoutChangingBalances() public {
        GuardProbe probe = new GuardProbe(address(this), registry, token);
        vm.prank(creator);
        uint256 id = probe.createCampaign("Title", "Description", 2 ether, deadline);
        vm.prank(alice);
        probe.contribute{value: 1 ether}(id);
        vm.warp(deadline);
        probe.finalize(id);
        uint256 beforeUser = alice.balance;
        uint256 beforeContract = address(probe).balance;
        vm.expectRevert(ReentrancyGuard.ReentrancyGuardReentrantCall.selector);
        vm.prank(alice);
        probe.refundWhileLocked(id);
        assertEq(alice.balance, beforeUser);
        assertEq(address(probe).balance, beforeContract);
        emit log_named_uint("Escrow before guarded call (wei)", beforeContract);
        emit log_named_uint("Escrow after guarded call (wei)", address(probe).balance);
        vm.prank(alice);
        probe.refund(id);
        assertEq(alice.balance, beforeUser + 1 ether);
        emit log_named_uint("Escrow after ordinary refund (wei)", address(probe).balance);
    }

    function testRewardCanBeClaimedBeforePayoutExactlyOnce() public {
        uint256 id = create(1 ether);
        donate(id, alice, 1 ether);
        vm.warp(deadline);
        crowd.finalize(id);
        vm.expectEmit(true, true, false, true, address(crowd));
        emit Crowdfunding.RewardClaimed(id, alice, 1 ether);
        vm.prank(alice);
        crowd.claimReward(id);
        assertEq(token.balanceOf(alice), 1 ether);
        assertEq(token.totalSupply(), 1 ether);
        (uint256 amount, bool claimed) = crowd.contributionOf(id, alice);
        assertEq(amount, 1 ether);
        assertTrue(claimed);
        vm.expectRevert(Crowdfunding.RewardAlreadyClaimed.selector);
        vm.prank(alice);
        crowd.claimReward(id);
    }

    function testRewardCanBeClaimedAfterPayoutAndByContributorsOnly() public {
        uint256 id = create(1 ether);
        donate(id, alice, 1 ether);
        vm.warp(deadline);
        crowd.finalize(id);
        vm.prank(creator);
        crowd.withdraw(id);
        vm.expectRevert(Crowdfunding.NothingToClaim.selector);
        vm.prank(bob);
        crowd.claimReward(id);
        vm.prank(alice);
        crowd.claimReward(id);
        assertEq(token.balanceOf(alice), 1 ether);
    }

    function testRewardsRejectFailedCampaign() public {
        uint256 id = create(2 ether);
        donate(id, alice, 1 ether);
        vm.warp(deadline);
        crowd.finalize(id);
        vm.expectRevert(abi.encodeWithSelector(Crowdfunding.WrongStatus.selector, Crowdfunding.Status.Failed));
        vm.prank(alice);
        crowd.claimReward(id);
    }

    function testMintPermissionAndZeroAmount() public {
        vm.expectPartialRevert(IAccessControl.AccessControlUnauthorizedAccount.selector);
        vm.prank(alice);
        token.mint(alice, 1 ether);
        vm.expectRevert(RewardToken.ZeroReward.selector);
        vm.prank(address(crowd));
        token.mint(alice, 0);
    }

    function testPauseBlocksCriticalOperationsAndFinalizationContinues() public {
        uint256 id = create(1 ether);
        uint256 failed = create(2 ether);
        donate(id, alice, 1 ether);
        donate(failed, alice, 1 ether);
        vm.expectEmit(false, false, false, true, address(crowd));
        emit Pausable.Paused(address(this));
        crowd.pause();
        vm.expectRevert(Pausable.EnforcedPause.selector);
        create(1 ether);
        vm.expectRevert(Pausable.EnforcedPause.selector);
        donate(id, bob, 1 ether);
        vm.warp(deadline);
        crowd.finalize(id);
        crowd.finalize(failed);
        vm.expectRevert(Pausable.EnforcedPause.selector);
        vm.prank(creator);
        crowd.withdraw(id);
        vm.expectRevert(Pausable.EnforcedPause.selector);
        vm.prank(alice);
        crowd.claimReward(id);
        vm.expectRevert(Pausable.EnforcedPause.selector);
        vm.prank(alice);
        crowd.refund(failed);
        vm.expectEmit(false, false, false, true, address(crowd));
        emit Pausable.Unpaused(address(this));
        crowd.unpause();
        vm.prank(alice);
        crowd.refund(failed);
        assertEq(crowd.totalEscrow(), 1 ether);
    }

    function testUnauthorizedCannotPauseOrResume() public {
        vm.startPrank(alice);
        vm.expectPartialRevert(IAccessControl.AccessControlUnauthorizedAccount.selector);
        crowd.pause();
        vm.expectPartialRevert(IAccessControl.AccessControlUnauthorizedAccount.selector);
        crowd.unpause();
        vm.stopPrank();
    }

    function testIsolationSurvivesRevocationOfCreator() public {
        uint256 id = create(1 ether);
        uint256 failed = create(3 ether);
        donate(id, alice, 1 ether);
        donate(failed, alice, 2 ether);
        registry.setCreator(creator, false);
        vm.warp(deadline);
        crowd.finalize(id);
        crowd.finalize(failed);
        vm.prank(creator);
        crowd.withdraw(id);
        assertEq(address(crowd).balance, 2 ether);
        assertEq(crowd.totalEscrow(), 2 ether);
        vm.prank(alice);
        crowd.refund(failed);
        assertEq(crowd.totalEscrow(), 0);
    }

    function testPagesRespectLimitOffsetAndEmptyTail() public {
        create(1);
        create(2);
        create(3);
        (Crowdfunding.Campaign[] memory items, uint256 total) = crowd.getCampaignPage(0, 2);
        assertEq(total, 3);
        assertEq(items.length, 2);
        assertEq(items[1].goal, 2);
        (items,) = crowd.getCampaignPage(2, 50);
        assertEq(items.length, 1);
        assertEq(items[0].goal, 3);
        (items,) = crowd.getCampaignPage(3, 10);
        assertEq(items.length, 0);
        vm.expectRevert(Crowdfunding.InvalidPage.selector);
        crowd.getCampaignPage(4, 1);
        vm.expectRevert(Crowdfunding.InvalidPage.selector);
        crowd.getCampaignPage(0, 0);
        vm.expectRevert(Crowdfunding.InvalidPage.selector);
        crowd.getCampaignPage(0, 51);
    }

    function testFuzzTwoCampaignsConserveIndependentEscrow(uint96 first, uint96 second) public {
        uint256 a = bound(first, 1, 10 ether);
        uint256 b = bound(second, 1, 10 ether);
        uint256 successful = create(a);
        uint256 failed = create(b + 1);
        donate(successful, alice, a);
        donate(failed, bob, b);
        vm.warp(deadline);
        crowd.finalize(successful);
        crowd.finalize(failed);
        vm.prank(creator);
        crowd.withdraw(successful);
        assertEq(crowd.totalEscrow(), b);
        vm.prank(bob);
        crowd.refund(failed);
        assertEq(crowd.totalEscrow(), 0);
    }
}

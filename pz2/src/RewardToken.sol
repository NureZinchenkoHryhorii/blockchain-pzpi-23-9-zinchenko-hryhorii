// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ERC20} from "@openzeppelin/contracts/token/ERC20/ERC20.sol";
import {IRewardToken} from "./interfaces/IRewardToken.sol";

/// @notice Transferable reward for contributors to successful campaigns.
contract RewardToken is ERC20, AccessControl, IRewardToken {
    /// @notice Role authorized to issue tokens.
    bytes32 public constant MINTER_ROLE = keccak256("MINTER_ROLE");

    error ZeroAdmin();
    error ZeroReward();

    /// @notice Assigns the token administrator without issuing supply.
    constructor(address admin) ERC20("CrowdFund Reward", "CFW") {
        if (admin == address(0)) revert ZeroAdmin();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    /// @inheritdoc IRewardToken
    function mint(address recipient, uint256 amount) external onlyRole(MINTER_ROLE) {
        if (amount == 0) revert ZeroReward();
        _mint(recipient, amount);
    }
}

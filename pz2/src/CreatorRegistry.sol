// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ICreatorRegistry} from "./interfaces/ICreatorRegistry.sol";

/// @notice Maintains the set of addresses allowed to open campaigns.
contract CreatorRegistry is AccessControl, ICreatorRegistry {
    /// @notice Role required when opening a new campaign.
    bytes32 public constant CREATOR_ROLE = keccak256("CREATOR_ROLE");

    error ZeroAccount();

    /// @notice Assigns the registry administrator.
    constructor(address admin) {
        if (admin == address(0)) revert ZeroAccount();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
    }

    /// @inheritdoc ICreatorRegistry
    function isCreator(address account) external view returns (bool) {
        return hasRole(CREATOR_ROLE, account);
    }

    /// @notice Grants or revokes the creator role. It emits the inherited role event on change.
    function setCreator(address account, bool enabled) external onlyRole(DEFAULT_ADMIN_ROLE) {
        if (account == address(0)) revert ZeroAccount();
        if (enabled) _grantRole(CREATOR_ROLE, account);
        else _revokeRole(CREATOR_ROLE, account);
    }
}

// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

/// @notice Reads authorization for creating crowdfunding campaigns.
interface ICreatorRegistry {
    /// @notice Indicates whether an account may create a campaign.
    function isCreator(address account) external view returns (bool);
}

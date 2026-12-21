// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

/// @notice Token issuance capability granted to the crowdfunding contract.
interface IRewardToken {
    /// @notice Issues reward units to an eligible address.
    function mint(address recipient, uint256 amount) external;
}

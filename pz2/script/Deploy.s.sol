// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {Script} from "forge-std/Script.sol";
import {CreatorRegistry} from "../src/CreatorRegistry.sol";
import {RewardToken} from "../src/RewardToken.sol";
import {Crowdfunding} from "../src/Crowdfunding.sol";

/// @notice Deploys and wires a standalone CrowdFund deployment in a supported test network.
contract Deploy is Script {
    error UnsupportedChain(uint256 actual);
    error UnexpectedChain(uint256 expected, uint256 actual);

    /// @notice Uses the selected Foundry signer to deploy the three production contracts.
    function run() external returns (CreatorRegistry registry, RewardToken token, Crowdfunding crowdfunding) {
        uint256 expected = vm.envUint("CROWDFUND_CHAIN_ID");
        if (block.chainid != 31337 && block.chainid != 11155111) revert UnsupportedChain(block.chainid);
        if (expected != block.chainid) revert UnexpectedChain(expected, block.chainid);
        address admin = vm.envAddress("CROWDFUND_ADMIN");
        address creator = vm.envOr("CROWDFUND_INITIAL_CREATOR", admin);

        vm.startBroadcast(admin);
        registry = new CreatorRegistry(admin);
        token = new RewardToken(admin);
        crowdfunding = new Crowdfunding(admin, registry, token);
        token.grantRole(token.MINTER_ROLE(), address(crowdfunding));
        registry.setCreator(creator, true);
        vm.stopBroadcast();
    }
}

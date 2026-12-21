// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {Test} from "forge-std/Test.sol";
import {CreatorRegistry} from "../src/CreatorRegistry.sol";
import {RewardToken} from "../src/RewardToken.sol";
import {Crowdfunding} from "../src/Crowdfunding.sol";

/// @dev Each measured call uses a separate test transaction after setUp.
contract GasMeter is Test {
    Crowdfunding crowd;
    address creator = makeAddr("meter-creator");
    address backer = makeAddr("meter-backer");
    uint64 deadline;

    function setUp() public {
        deadline = uint64(block.timestamp + 120);
        CreatorRegistry registry = new CreatorRegistry(address(this));
        RewardToken token = new RewardToken(address(this));
        crowd = new Crowdfunding(address(this), registry, token);
        registry.setCreator(creator, true);
        token.grantRole(token.MINTER_ROLE(), address(crowd));
        vm.deal(backer, 3 ether);
        vm.prank(creator);
        crowd.createCampaign("CrowdFund", "Equipment", 1 ether, deadline);
        vm.prank(backer);
        crowd.contribute{value: 1 ether}(0);
        vm.warp(deadline);
        crowd.finalize(0);
    }

    function testMeasureCampaignCreation() public {
        vm.prank(creator);
        crowd.createCampaign("CrowdFund", "Equipment", 1 ether, deadline + 60);
    }

    function testMeasureRewardClaim() public {
        vm.prank(backer);
        crowd.claimReward(0);
    }
}

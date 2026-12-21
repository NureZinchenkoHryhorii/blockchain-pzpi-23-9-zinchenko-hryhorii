// SPDX-License-Identifier: MIT
pragma solidity 0.8.28;

import {Test} from "forge-std/Test.sol";
import {CreatorRegistry} from "../src/CreatorRegistry.sol";
import {RewardToken} from "../src/RewardToken.sol";
import {Crowdfunding} from "../src/Crowdfunding.sol";

contract CampaignHandler is Test {
    Crowdfunding internal immutable crowd;
    address internal immutable creator;
    address[2] public actors;
    uint256[3] public deadlines;
    uint256[3] public goals;
    uint256[3] public raised;
    uint8[3] public phases;
    uint256[2][3] public deposits;
    uint256[2][3] public refunds;
    uint256[2][3] public rewards;
    uint256[3] public payouts;
    uint256 public forced;

    constructor(Crowdfunding crowd_, address creator_) {
        crowd = crowd_;
        creator = creator_;
        actors = [makeAddr("fuzzAlice"), makeAddr("fuzzBob")];
        deadlines = [uint256(200), 300, 400];
        goals = [uint256(1 ether), 2 ether, 4 ether];
        phases = [uint8(1), 1, 1];
        for (uint256 i; i < 3; ++i) {
            vm.prank(creator);
            crowd.createCampaign("Title", "Description", goals[i], uint64(deadlines[i]));
        }
        for (uint256 i; i < 2; ++i) vm.deal(actors[i], 100 ether);
    }

    function contribute(uint8 pick, uint8 person, uint96 value) external {
        uint256 id = pick % 3;
        uint256 who = person % 2;
        uint256 amount = bound(value, 1, 2 ether);
        if (phases[id] != 1 || block.timestamp >= deadlines[id] || actors[who].balance < amount) return;
        vm.prank(actors[who]);
        crowd.contribute{value: amount}(id);
        raised[id] += amount;
        deposits[id][who] += amount;
    }

    function advance(uint16 delta) external {
        vm.warp(block.timestamp + bound(delta, 1, 60));
    }

    function finalize(uint8 pick) external {
        uint256 id = pick % 3;
        if (phases[id] != 1 || block.timestamp < deadlines[id]) return;
        crowd.finalize(id);
        phases[id] = raised[id] >= goals[id] ? 2 : 3;
    }

    function withdraw(uint8 pick) external {
        uint256 id = pick % 3;
        if (phases[id] == 4) {
            vm.prank(creator);
            (bool repeated,) = address(crowd).call(abi.encodeCall(crowd.withdraw, (id)));
            assertFalse(repeated);
        } else if (phases[id] == 2) {
            uint256 beforeBalance = creator.balance;
            vm.prank(creator);
            crowd.withdraw(id);
            payouts[id] = creator.balance - beforeBalance;
            phases[id] = 4;
        }
    }

    function refund(uint8 pick, uint8 person) external {
        uint256 id = pick % 3;
        uint256 who = person % 2;
        if (phases[id] != 3 || deposits[id][who] == 0) return;
        if (refunds[id][who] > 0) {
            vm.prank(actors[who]);
            (bool repeated,) = address(crowd).call(abi.encodeCall(crowd.refund, (id)));
            assertFalse(repeated);
        } else {
            uint256 beforeBalance = actors[who].balance;
            vm.prank(actors[who]);
            crowd.refund(id);
            refunds[id][who] = actors[who].balance - beforeBalance;
        }
    }

    function reward(uint8 pick, uint8 person) external {
        uint256 id = pick % 3;
        uint256 who = person % 2;
        if ((phases[id] != 2 && phases[id] != 4) || deposits[id][who] == 0) return;
        if (rewards[id][who] > 0) {
            vm.prank(actors[who]);
            (bool repeated,) = address(crowd).call(abi.encodeCall(crowd.claimReward, (id)));
            assertFalse(repeated);
        } else {
            vm.prank(actors[who]);
            crowd.claimReward(id);
            rewards[id][who] = deposits[id][who];
        }
    }

    function injectForcedEther(uint96 value) external {
        uint256 amount = bound(value, 1, 1 ether);
        vm.deal(address(crowd), address(crowd).balance + amount);
        forced += amount;
    }
}

contract AccountingInvariantTest is Test {
    Crowdfunding internal crowd;
    RewardToken internal token;
    CampaignHandler internal handler;

    function setUp() public {
        vm.warp(100);
        address creator = makeAddr("fuzzCreator");
        CreatorRegistry registry = new CreatorRegistry(address(this));
        token = new RewardToken(address(this));
        crowd = new Crowdfunding(address(this), registry, token);
        token.grantRole(token.MINTER_ROLE(), address(crowd));
        registry.setCreator(creator, true);
        handler = new CampaignHandler(crowd, creator);
        bytes4[] memory actions = new bytes4[](7);
        actions[0] = handler.contribute.selector;
        actions[1] = handler.advance.selector;
        actions[2] = handler.finalize.selector;
        actions[3] = handler.withdraw.selector;
        actions[4] = handler.refund.selector;
        actions[5] = handler.reward.selector;
        actions[6] = handler.injectForcedEther.selector;
        targetContract(address(handler));
        targetSelector(FuzzSelector(address(handler), actions));
    }

    function invariant_EscrowIsPreciselyTheSumOfUnpaidObligations() public view {
        uint256 liabilities;
        for (uint256 id; id < 3; ++id) {
            liabilities += handler.raised(id) - handler.payouts(id) - handler.refunds(id, 0) - handler.refunds(id, 1);
        }
        assertEq(crowd.totalEscrow(), liabilities);
        assertGe(address(crowd).balance, liabilities);
        assertEq(address(crowd).balance - liabilities, handler.forced());
    }

    function invariant_CampaignsAndAccountsStayIsolated() public view {
        for (uint256 id; id < 3; ++id) {
            Crowdfunding.Campaign memory campaign = crowd.getCampaign(id);
            assertEq(campaign.raised, handler.raised(id));
            assertEq(uint8(campaign.status), handler.phases(id));
            for (uint256 who; who < 2; ++who) {
                (uint256 due, bool rewarded) = crowd.contributionOf(id, handler.actors(who));
                assertEq(due, handler.deposits(id, who) - handler.refunds(id, who));
                assertEq(rewarded, handler.rewards(id, who) != 0);
            }
            assertEq(handler.payouts(id), handler.phases(id) == 4 ? campaign.raised : 0);
        }
    }

    function invariant_RewardSupplyMatchesUniqueEntitlements() public view {
        uint256 total;
        for (uint256 who; who < 2; ++who) {
            uint256 expected;
            for (uint256 id; id < 3; ++id) expected += handler.rewards(id, who);
            assertEq(token.balanceOf(handler.actors(who)), expected);
            total += expected;
        }
        assertEq(token.totalSupply(), total);
    }
}

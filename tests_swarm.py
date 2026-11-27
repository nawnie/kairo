import unittest

from kairo_swarm import design_swarm, parse_swarm_command


class SwarmDesignTests(unittest.TestCase):
    def test_requested_command_builds_two_coordinators(self):
        design = parse_swarm_command("swarm --agents 10 --coordinator 2")
        self.assertEqual((design.agents, design.coordinators), (10, 2))
        self.assertEqual(len(design.members), 10)
        self.assertEqual([m.role for m in design.members].count("coordinator"), 2)
        self.assertEqual(design.members[2].coordinator, "coordinator-1")
        self.assertEqual(design.members[3].coordinator, "coordinator-2")

    def test_two_toggles_are_exposed_and_switchable(self):
        design = parse_swarm_command("swarm --agents 4 --coordinator 1 --unbounded --shared-review")
        self.assertFalse(design.bounded)
        self.assertFalse(design.independent)
        self.assertEqual(design.to_dict()["bounded"], False)
        self.assertEqual(design.to_dict()["independent"], False)

    def test_invalid_topology_is_rejected(self):
        with self.assertRaises(ValueError):
            design_swarm(2, 3)
        with self.assertRaises(ValueError):
            parse_swarm_command("swarm --agents 0 --coordinator 1")


if __name__ == "__main__":
    unittest.main()

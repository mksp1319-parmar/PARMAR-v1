import unittest

import numpy as np

from export_gnm_expression_bank import build_expression_bank


class FakeGNM:
    identity_dim = 2
    expression_dim = 3
    num_joints = 2
    version = "3.0"
    variant = "head"
    num_vertices = 4
    triangles = np.asarray([[0, 1, 2], [0, 2, 3]], dtype=np.int32)
    vertex_uvs = np.zeros((4, 2), dtype=np.float32)
    template_joint_positions = np.zeros((2, 3), dtype=np.float32)
    skinning_weights = np.ones((2, 4), dtype=np.float32) * 0.5
    joint_names = ("root", "head")
    joint_parent_indices = np.asarray([-1, 0], dtype=np.int32)
    vertex_group_names = ("head",)
    vertex_groups = np.ones((1, 4), dtype=np.float32)
    mesh_component_names = ("skin",)

    def __call__(self, identity, expression, rotations, translation):
        base = np.asarray(
            [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
            dtype=np.float32,
        )
        return base + float(expression[0]) * np.asarray(
            [[0, 0, 0], [0, 0, 0], [0, 0.25, 0], [0, 0.25, 0]],
            dtype=np.float32,
        )


class FakeSampler:
    def sample_expression(self, label, num_samples, rng):
        return np.asarray([[float(label), 0.0, 0.0]], dtype=np.float32)


class FakeExpression:
    HAPPY = 1
    SURPRISE = 2


class ExpressionBankTests(unittest.TestCase):
    def test_builds_stable_topology_and_expression_deltas(self):
        first = build_expression_bank(
            FakeGNM(), FakeSampler(), FakeExpression,
            ["happy", "surprise"], seed=17,
        )
        second = build_expression_bank(
            FakeGNM(), FakeSampler(), FakeExpression,
            ["happy", "surprise"], seed=17,
        )
        self.assertEqual(first["neutral_vertices"].shape, (4, 3))
        self.assertEqual(first["triangles"].shape, (2, 3))
        self.assertEqual(first["expression_deltas"].shape, (2, 4, 3))
        self.assertEqual(first["expression_vectors"].shape, (2, 3))
        np.testing.assert_array_equal(
            first["expression_deltas"], second["expression_deltas"]
        )
        self.assertGreater(
            float(np.max(np.abs(first["expression_deltas"]))), 0.0
        )

    def test_rejects_unknown_expression_names(self):
        with self.assertRaisesRegex(ValueError, "Unknown GNM expression"):
            build_expression_bank(
                FakeGNM(), FakeSampler(), FakeExpression, ["anger"]
            )

    def test_rejects_duplicate_expression_names(self):
        with self.assertRaisesRegex(ValueError, "unique"):
            build_expression_bank(
                FakeGNM(), FakeSampler(), FakeExpression, ["happy", "happy"]
            )

    def test_rejects_sampler_dimension_mismatch(self):
        class BadSampler:
            def sample_expression(self, label, num_samples, rng):
                return np.zeros((1, 2), dtype=np.float32)

        with self.assertRaisesRegex(ValueError, "sampler output"):
            build_expression_bank(
                FakeGNM(), BadSampler(), FakeExpression, ["happy"]
            )

    def test_rejects_empty_deformation(self):
        class NeutralSampler:
            def sample_expression(self, label, num_samples, rng):
                return np.zeros((1, 3), dtype=np.float32)

        with self.assertRaisesRegex(ValueError, "no measurable deformation"):
            build_expression_bank(
                FakeGNM(), NeutralSampler(), FakeExpression, ["happy"]
            )


if __name__ == "__main__":
    unittest.main()

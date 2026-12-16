import unittest

from local_ai_model_hub.embedding import EmbeddingError, build_batch


class EmbeddingTest(unittest.TestCase):
    def test_batch_normalizes_and_records_dimension(self):
        batch = build_batch([[3, 4], [0, 2]], "embedding-v1")
        self.assertEqual((batch.dimension, batch.normalized), (2, True))
        self.assertAlmostEqual(sum(value * value for value in batch.vectors[0]), 1.0)
        with self.assertRaisesRegex(EmbeddingError, "dimension_mismatch"):
            build_batch([[1, 2], [1]], "embedding-v1")


if __name__ == "__main__":
    unittest.main()

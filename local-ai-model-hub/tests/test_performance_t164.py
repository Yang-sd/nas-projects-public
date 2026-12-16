import unittest

from local_ai_model_hub.performance import PerformanceSample


class PerformanceT164Test(unittest.TestCase):
    def test_text_token_rate_and_music_realtime_factor(self):
        text = PerformanceSample("qwen-v1", "text", cold_start_ms=1000, warm_start_ms=100, tokens=200, generation_ms=5000)
        self.assertEqual(text.projection()["tokensPerSecond"], 40.0)
        music = PerformanceSample("ace-v1", "music", audio_seconds=10, generation_ms=5000)
        self.assertEqual(music.projection()["realtimeFactor"], 2.0)

    def test_unknown_measurements_remain_null_and_invalid_values_fail(self):
        image = PerformanceSample("image-v1", "image")
        self.assertIsNone(image.projection()["tokensPerSecond"])
        self.assertIsNone(image.projection()["realtimeFactor"])
        with self.assertRaisesRegex(ValueError, "generation"):
            PerformanceSample("x", "text", generation_ms=-1).validate()


if __name__ == "__main__":
    unittest.main()

import unittest

from local_ai_model_hub.music_params import MusicGenerationParameters, MusicParameterError, validate_music_parameters


class MusicParamsTest(unittest.TestCase):
    def test_music_parameters_and_bounds(self):
        params = validate_music_parameters(MusicGenerationParameters(lyrics="verse", tempo_bpm=120, duration_seconds=60))
        self.assertEqual(params.tempo_bpm, 120)
        with self.assertRaisesRegex(MusicParameterError, "tempo"):
            validate_music_parameters(MusicGenerationParameters(tempo_bpm=500))
        with self.assertRaisesRegex(MusicParameterError, "duration"):
            validate_music_parameters(MusicGenerationParameters(duration_seconds=0))


if __name__ == "__main__":
    unittest.main()

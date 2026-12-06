import unittest

from fclipper_engine import Engine


class EngineTests(unittest.TestCase):
    def test_import_and_availability_detection(self):
        engine = Engine()
        self.assertIsInstance(engine.is_available(), bool)
        version = engine.get_version()
        self.assertTrue(version.startswith(("rust/", "python-fallback/")))
        if engine.is_available():
            self.assertTrue(engine.initialize())

    def test_benchmark_runs_and_returns_consistent_result(self):
        engine = Engine()
        result = engine.run_benchmark(250)
        self.assertIn(result.backend, ("rust", "python"))
        self.assertEqual(result.iterations, 250)
        self.assertGreaterEqual(result.elapsed_ms, 0.0)
        self.assertGreaterEqual(result.checksum, 0)

    def test_fallback_works_when_extension_is_unavailable(self):
        engine = Engine()
        expected_checksum = engine.run_benchmark(50).checksum
        engine._native = None
        self.assertFalse(engine.is_available())
        self.assertFalse(engine.initialize())
        self.assertEqual(engine.get_version(), "python-fallback/0.1.0")
        result = engine.run_benchmark(50)
        self.assertEqual(result.backend, "python")
        self.assertEqual(result.checksum, expected_checksum)

    def test_native_error_falls_back_without_escaping(self):
        class BrokenNative:
            @staticmethod
            def run_benchmark(_iterations):
                raise RuntimeError("simulated native failure")

        engine = Engine()
        engine._native = BrokenNative()
        result = engine.run_benchmark(20)
        self.assertEqual(result.backend, "python")
        self.assertIn("simulated native failure", result.fallback_reason)
        self.assertIn("simulated native failure", engine.last_error)

    def test_bad_benchmark_arguments_are_rejected(self):
        engine = Engine()
        for invalid in (0, -1, 10_000_001):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    engine.run_benchmark(invalid)
        with self.assertRaises(TypeError):
            engine.run_benchmark(True)

    def test_native_errors_are_translated_when_extension_is_present(self):
        engine = Engine()
        if not engine.is_available():
            self.skipTest("optional Rust extension is not built")
        with self.assertRaises(ValueError):
            engine._native.run_benchmark(0)

    def test_native_initialization_error_disables_extension(self):
        class BrokenNative:
            @staticmethod
            def initialize():
                raise RuntimeError("simulated init failure")

        engine = Engine()
        engine._native = BrokenNative()
        self.assertFalse(engine.initialize())
        self.assertFalse(engine.is_available())
        self.assertIn("simulated init failure", engine.last_error)


if __name__ == "__main__":
    unittest.main()

import unittest

from local_ai_model_hub.release_flow import LifecycleFlow


class ReleaseFlowT172Test(unittest.TestCase):
    def test_main_lifecycle_and_delete_gate(self):
        flow = LifecycleFlow("m1")
        with self.assertRaisesRegex(ValueError, "license"):
            flow.download()
        flow.approve_license(); flow.download(); flow.verify(); flow.load(); flow.complete_job(); flow.save_result(); flow.approve_lora()
        flow.active_references = 1
        with self.assertRaisesRegex(ValueError, "references"):
            flow.delete()
        flow.active_references = 0
        flow.delete()
        self.assertTrue(flow.deleted)

    def test_order_guards(self):
        flow = LifecycleFlow("m1")
        with self.assertRaisesRegex(ValueError, "download"):
            flow.verify()
        flow.approve_license(); flow.download()
        with self.assertRaisesRegex(ValueError, "verification"):
            flow.load()


if __name__ == "__main__":
    unittest.main()

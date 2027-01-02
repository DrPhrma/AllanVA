import unittest
from unittest.mock import MagicMock, Mock, patch

from nexus import router, vision


class VisionBYOKTests(unittest.TestCase):
    def test_anthropic_image_data_url_maps_to_native_image_block(self):
        data_url = "data:image/jpeg;base64,QUJDRA=="
        converted = router._anthropic_messages([{
            "role": "user",
            "content": [
                {"type": "text", "text": "Describe this."},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }])
        blocks = converted[1][0]["content"]
        self.assertEqual(blocks[0], {"type": "text", "text": "Describe this."})
        self.assertEqual(blocks[1], {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg",
                       "data": "QUJDRA=="},
        })

    def test_gemini_image_data_url_maps_to_inline_data(self):
        data_url = "data:image/png;base64,QUJDRA=="
        _, contents = router._gemini_messages([{
            "role": "user",
            "content": [
                {"type": "text", "text": "Read this."},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }])
        self.assertEqual(contents[0]["parts"][1], {
            "inline_data": {"mime_type": "image/png", "data": "QUJDRA=="}
        })

    def test_native_image_mapping_rejects_remote_urls(self):
        with self.assertRaisesRegex(router.RouterError, "locally supplied"):
            router._image_data_url({
                "image_url": {"url": "https://example.com/photo.jpg"}
            })

    def test_vision_uses_active_encrypted_byok_profile_without_fallback(self):
        expected = {"ok": True, "message": {"content": "A bicycle."}}
        with patch("nexus.vision._encode", return_value="QUJDRA=="), \
             patch("nexus.config.get_active_byok_name", return_value="gemini"), \
             patch("nexus.config.get_byok_config", return_value={
                 "model": "text-model", "vision_model": "vision-model"
             }), \
             patch("nexus.router.route_chat", return_value=expected) as route:
            answer = vision._ask("/private/photo.jpg", "Describe it.")
        self.assertEqual(answer, "A bicycle.")
        self.assertEqual(route.call_args.kwargs["provider"], "gemini")
        self.assertEqual(route.call_args.kwargs["model"], "vision-model")
        self.assertFalse(route.call_args.kwargs["allow_fallback"])
        sent = route.call_args.args[0][0]["content"]
        self.assertEqual(sent[1]["image_url"]["url"], "data:image/jpeg;base64,QUJDRA==")

    def test_byok_profile_preserves_optional_vision_model(self):
        cleaned = router.config._clean_profile({
            "base_url": "https://api.example.test/v1",
            "model": "chat-model", "vision_model": "vision-model",
            "api_key": "test-key", "kind": "openai_compat",
        })
        self.assertEqual(cleaned["model"], "chat-model")
        self.assertEqual(cleaned["vision_model"], "vision-model")

    def test_photo_index_reanalyses_when_vision_model_changes(self):
        db = Mock()
        cursor = MagicMock()
        cached_row = ("/photos/pic.jpg", 123, 456.0, "old-vision-model")
        cursor.fetchall.return_value = [cached_row]
        cursor.__iter__.return_value = iter([cached_row])
        db.execute.return_value = cursor
        with patch("nexus.vision.allowed", return_value=True), \
             patch("nexus.vision.connect", return_value=db), \
             patch("nexus.vision._photos", return_value=[
                 ("/photos/pic.jpg", 123, 456.0),
             ]), \
             patch("nexus.vision.model", return_value="new-vision-model"), \
             patch("nexus.vision.os.path.isfile", return_value=True), \
             patch("nexus.vision.analyse", return_value={
                 "description": "A bicycle.", "objects": ["bicycle"],
                 "has_text": False,
             }) as analyse, \
             patch("nexus.vision._store") as store:
            result = vision.index_photos(limit=1)
        self.assertEqual(result["analysed_now"], 1)
        analyse.assert_called_once_with("/photos/pic.jpg")
        store.assert_called_once()

    def test_vision_refuses_cloud_upload_without_active_profile(self):
        with patch("nexus.vision._encode", return_value="QUJDRA=="), \
             patch("nexus.config.get_active_byok_name", return_value=""):
            with self.assertRaisesRegex(vision.VisionError, "No active AllanVA BYOK"):
                vision._ask("/private/photo.jpg", "Describe it.")


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import unittest
from unittest.mock import patch

from nexus import media_library
from allanva.tools import ToolRegistry


class MediaLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_shared = media_library.phone.SHARED
        media_library.phone.SHARED = self.temp.name
        self.music = os.path.join(self.temp.name, "Music")
        os.makedirs(self.music)
        self.track = os.path.join(self.music, "Example Artist - Sample Track.mp3")
        with open(self.track, "wb") as handle:
            handle.write(b"fake audio data")

    def tearDown(self):
        media_library.phone.SHARED = self.old_shared
        self.temp.cleanup()

    def test_search_finds_audio_by_filename_when_tags_unavailable(self):
        result = media_library.search_music({"query": "Sample Track", "field": "title"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["found"], 1)
        self.assertIn("Sample Track", result["results"][0]["title"])

    def test_scan_ignores_non_audio_and_symlink_files(self):
        with open(os.path.join(self.music, "notes.txt"), "w") as handle:
            handle.write("not music")
        link = os.path.join(self.music, "linked.mp3")
        try:
            os.symlink(self.track, link)
        except OSError:
            self.skipTest("symlinks unavailable")
        result = media_library.scan_music()
        self.assertEqual(result["count"], 1)

    def test_agent_registry_requires_approval_for_playlist_creation(self):
        seen = []
        registry = ToolRegistry(approval_callback=lambda action: seen.append(action) or False)
        result = registry.execute("create_music_playlist", '{"query":"rock","name":"Rock Mix"}')
        self.assertTrue(result["cancelled"])
        self.assertEqual(len(seen), 1)
        self.assertIn("create_music_playlist", seen[0])

    @patch("nexus.media_library.fo._gate", return_value={"cancelled": True})
    def test_declined_playlist_does_not_create_folder(self, gate):
        result = media_library.create_music_playlist({
            "query": "Sample Track", "field": "title", "name": "Test Mix"
        })
        self.assertIn("cancelled", result)
        self.assertFalse(os.path.exists(os.path.join(self.music, media_library.PLAYLIST_DIRNAME)))

    @patch("nexus.media_library.fo._gate", return_value=None)
    def test_playlist_is_created_without_overwriting_tracks(self, gate):
        result = media_library.create_music_playlist({
            "query": "Sample Track", "field": "title", "name": "Test Mix"
        })
        self.assertTrue(result["ok"])
        self.assertEqual(result["tracks"], 1)
        with open(result["playlist"], encoding="utf-8") as handle:
            content = handle.read()
        self.assertTrue(content.startswith("#EXTM3U"))
        self.assertIn(self.track, content)
        self.assertTrue(os.path.isfile(self.track))

    @patch("nexus.media_library.fo._gate", return_value=None)
    def test_local_playlists_can_be_listed_and_searched(self, gate):
        created = media_library.create_music_playlist({
            "query": "Sample Track", "field": "title", "name": "Rock Mix"
        })
        self.assertTrue(created["ok"])
        listed = media_library.list_music_playlists({})
        self.assertEqual(listed["count"], 1)
        self.assertEqual(listed["playlists"][0]["name"], "Rock Mix")
        found = media_library.search_music_playlists({"query": "Sample Track"})
        self.assertEqual(found["found"], 1)
        self.assertEqual(found["results"][0]["playlist"], "Rock Mix")

    def test_playlist_reader_ignores_entries_outside_shared_storage(self):
        directory = os.path.join(self.music, media_library.PLAYLIST_DIRNAME)
        os.makedirs(directory)
        outside = os.path.join(self.temp.name, "..", "outside-track.mp3")
        playlist = os.path.join(directory, "Unsafe.m3u8")
        with open(playlist, "w", encoding="utf-8") as handle:
            handle.write("#EXTM3U\n" + os.path.realpath(outside) + "\n")
        parsed = media_library._read_playlist(playlist, os.path.realpath(self.temp.name))
        self.assertTrue(parsed["ok"])
        self.assertEqual(parsed["count"], 0)

    def test_playlist_listing_ignores_symlinked_playlist(self):
        directory = os.path.join(self.music, media_library.PLAYLIST_DIRNAME)
        os.makedirs(directory)
        target = os.path.join(directory, "real.m3u8")
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("#EXTM3U\n")
        link = os.path.join(directory, "linked.m3u8")
        try:
            os.symlink(target, link)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertEqual(media_library.list_music_playlists({})["count"], 1)

    @patch("nexus.media_library.fo._gate", return_value=None)
    def test_add_music_appends_new_tracks_without_duplicates(self, gate):
        created = media_library.create_music_playlist({
            "query": "Sample Track", "field": "title", "name": "Append Mix"
        })
        self.assertTrue(created["ok"])
        second = os.path.join(self.music, "Another Artist - Second Track.mp3")
        with open(second, "wb") as handle:
            handle.write(b"fake audio")
        result = media_library.add_music_to_playlist({
            "name": "Append Mix", "query": "Second Track", "field": "title"
        })
        self.assertTrue(result["ok"])
        self.assertEqual(result["added"], 1)
        again = media_library.add_music_to_playlist({
            "name": "Append Mix", "query": "Second Track", "field": "title"
        })
        self.assertEqual(again["added"], 0)
        parsed = media_library._read_playlist(created["playlist"], os.path.realpath(self.temp.name))
        self.assertEqual(parsed["count"], 2)

    @patch("nexus.media_library.fo._gate")
    def test_declined_append_leaves_playlist_unchanged(self, gate):
        gate.side_effect = [None, {"cancelled": True}]
        created = media_library.create_music_playlist({
            "query": "Sample Track", "field": "title", "name": "Decline Mix"
        })
        second = os.path.join(self.music, "Second Track.mp3")
        with open(second, "wb") as handle:
            handle.write(b"audio")
        with open(created["playlist"], encoding="utf-8") as handle:
            before = handle.read()
        result = media_library.add_music_to_playlist({
            "name": "Decline Mix", "query": "Second Track", "field": "title"
        })
        self.assertTrue(result["cancelled"])
        with open(created["playlist"], encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)

    def test_playlist_append_requires_registry_approval(self):
        seen = []
        registry = ToolRegistry(approval_callback=lambda action: seen.append(action) or False)
        result = registry.execute("add_music_to_playlist", '{"name":"Mix","query":"artist"}')
        self.assertTrue(result["cancelled"])
        self.assertIn("add_music_to_playlist", seen[0])

    @patch("nexus.media_library.fo._gate", return_value=None)
    def test_existing_playlist_is_never_overwritten(self, gate):
        directory = os.path.join(self.music, media_library.PLAYLIST_DIRNAME)
        os.makedirs(directory)
        target = os.path.join(directory, "Test Mix.m3u8")
        with open(target, "w") as handle:
            handle.write("keep me")
        result = media_library.create_music_playlist({
            "query": "Sample Track", "field": "title", "name": "Test Mix"
        })
        self.assertFalse(result["ok"])
        with open(target) as handle:
            self.assertEqual(handle.read(), "keep me")
        gate.assert_not_called()


if __name__ == "__main__":
    unittest.main()

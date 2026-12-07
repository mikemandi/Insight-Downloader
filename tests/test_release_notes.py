import unittest

from tools.release_notes import release_notes


class ReleaseNotesTests(unittest.TestCase):
    def test_legacy_link_precedes_the_current_clients_update_instructions(self):
        history = "# CFORMA 1.2.3\n\nИнструкция CFORMA\n\n# CFORMA 1.2.2\nСтарая инструкция\n"
        notes = release_notes("1.2.3", "owner/project", history)
        self.assertIn("Insight Downloader 0.7.3", notes.splitlines()[0])
        self.assertIn("(https://github.com/owner/project/releases/download/v1.2.3/CFORMASetup-v1.2.3.exe)", notes.splitlines()[0])
        self.assertLess(notes.index("[Errno 13]"), notes.index("Инструкция CFORMA"))
        self.assertNotIn("Старая инструкция", notes)

    def test_missing_changelog_entry_still_offers_this_versions_installer(self):
        notes = release_notes("1.0.0", "mikemandi/CFORMA", "# CFORMA 1.0.01\nUnrelated\n")
        self.assertIn("CFORMASetup-v1.0.0.exe", notes.splitlines()[0])
        self.assertNotIn("Unrelated", notes)

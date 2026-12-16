"""The new instant open words stay out of hidden and protected folders, and a news site's account pages still ask."""
import os

from freefall import apps
from freefall.safety.addresses import judge_address


def test_folder_scan_skips_hidden_and_protected_folders(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    for d in ("Dropbox/.ssh", "Dropbox/Taxes", "Documents/Taxes", "Desktop/Taxes", "Downloads/Taxes", "Library/Taxes", "Developer/.git"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "Dev").symlink_to(tmp_path / "Documents")  # a link into a protected folder
    (tmp_path / "Docs").symlink_to("documents")  # the same folder, spelled with other capitals
    listed = []
    real = os.listdir
    monkeypatch.setattr(os, "listdir", lambda p: listed.append(p) or real(p))
    assert apps.folder(".ssh") is None and apps.folder(".git") is None
    assert apps.folder("taxes") == "~/Dropbox/Taxes"  # the only one outside the protected folders
    protected = {str(tmp_path / n) for n in ("Desktop", "Documents", "Downloads", "Library", "Dev", "Docs")}
    assert not protected & set(listed)


def test_news_account_pages_ask_and_the_news_still_opens():
    for url in ("https://www.nytimes.com/account", "https://www.nytimes.com/subscription", "https://www.wsj.com/account/settings",
                "https://www.wsj.com/client/login", "https://myaccount.nytimes.com/seg", "https://www.theguardian.com/profile"):
        assert judge_address(url, "https").action == "confirm", url
    for url in ("https://www.nytimes.com/section/world", "https://www.bbc.com/news", "https://www.nytimes.com"):
        assert judge_address(url, "https").action == "allow", url

"""Page object for the global settings dialog and its provider cards."""

from playwright.sync_api import Locator, Page, expect


class SettingsPage:
    def __init__(self, page: Page, base_url: str) -> None:
        self.page = page
        self.base_url = base_url

    def open(self) -> None:
        self.page.goto(self.base_url, wait_until="networkidle")
        self.opener.click()
        expect(self.dialog).to_be_visible()

    @property
    def opener(self) -> Locator:
        return self.page.get_by_role("button", name="Настройки", exact=True)

    @property
    def dialog(self) -> Locator:
        return self.page.get_by_role("dialog", name="Настройки", exact=True)

    @property
    def config_dialog(self) -> Locator:
        return self.page.get_by_role("dialog", name="Конфигурация", exact=True)

    def card(self, provider: str) -> Locator:
        return self.dialog.get_by_role("article", name=provider, exact=True)

    def expand(self, provider: str) -> Locator:
        card = self.card(provider)
        card.get_by_role("button", name=provider).click()
        expect(card.get_by_label("API-ключ", exact=True)).to_be_visible()
        return card

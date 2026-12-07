"""Browser checks for the official provider catalog and settings dialog."""

import pytest
from playwright.sync_api import expect

from pages.settings import SettingsPage

pytestmark = pytest.mark.isolated_projects

PROVIDER = "Google Gemini"
KEY = "qa-secret-key"

CATALOG = [
    "openai", "google", "google-ai-overviews", "deepseek", "anthropic",
    "xai", "perplexity", "yandex", "yandex-gensearch", "mistral",
]


def test_catalog_is_fixed_and_serialized_without_credentials(page, project_instance):
    settings = SettingsPage(page, project_instance)
    settings.open()
    expect(settings.dialog.get_by_role("tabpanel", name="Модели", exact=True)).to_be_visible()
    tabs = settings.dialog.get_by_role("tab")
    expect(tabs).to_have_text(["Модели", "Поисковые системы", "Служебная LLM", "Тарифы"])
    expect(tabs.first).to_have_attribute("aria-selected", "true")
    cards = settings.dialog.locator("[data-provider]")
    expect(cards).to_have_count(len(CATALOG))
    assert set(cards.evaluate_all("cards => cards.map(card => card.dataset.provider)")) == set(CATALOG)
    expect(settings.dialog.get_by_role("button", name="Добавить провайдера")).to_have_count(0)
    card = settings.expand(PROVIDER)
    expect(card.get_by_label("Адрес API")).to_have_count(0)
    expect(card.get_by_label("ID модели")).to_have_count(0)
    expect(card.get_by_label("Folder ID")).to_have_count(0)
    expect(settings.expand("Алиса AI в Чате").get_by_label("Folder ID")).to_be_visible()

    response = page.request.get(project_instance + "/api/v1/settings/providers")
    assert response.ok
    assert {item["id"] for item in response.json()} == set(CATALOG)
    assert "api_key" not in response.text()
    assert "fake-key" not in page.content()
    assert page.request.get(project_instance + "/settings").status == 404


def test_model_discovery_save_change_and_disconnect(page, project_instance):
    settings = SettingsPage(page, project_instance)
    settings.open()
    card = settings.expand(PROVIDER)
    key = card.get_by_label("API-ключ", exact=True)
    discover = card.get_by_role("button", name="Показать модели")
    expect(discover).to_be_disabled()
    key.fill(KEY)
    discover.click()
    expect(card.get_by_role("radio")).to_have_count(2)
    card.get_by_label("Поиск модели").fill("second")
    expect(card.get_by_role("radio")).to_have_count(1)
    card.get_by_role("radio", name="Вторая QA модель qa-second").check()
    expect(card.get_by_label("Интернет-поиск")).to_be_disabled()
    card.get_by_role("button", name="Проверить подключение").click()
    expect(card.get_by_role("status")).to_have_text("Проверка подключения прошла успешно")
    card.get_by_role("button", name="Сохранить настройки").click()
    expect(card.get_by_role("status")).to_have_text("Настройки сохранены")
    expect(key).to_have_value("")

    settings.dialog.get_by_role("button", name="Открыть конфигурацию").click()
    expect(settings.config_dialog.get_by_role("heading", name="Конфигурация")).to_be_visible()
    for section in ('"providers"', '"search"', '"seo"'):
        expect(settings.config_dialog.locator("pre")).to_contain_text(section)
    expect(settings.config_dialog).not_to_contain_text(KEY)

    settings.open()
    card = settings.expand(PROVIDER)
    expect(card.get_by_text("Вторая QA модель", exact=True)).to_have_count(2)
    assert KEY not in page.content()
    card.get_by_role("button", name="Показать модели").click()
    card.get_by_role("radio", name="Первая QA модель qa-first").check()
    card.get_by_role("button", name="Сохранить настройки").click()
    expect(card.get_by_role("status")).to_have_text("Настройки сохранены")
    page.once("dialog", lambda dialog: dialog.accept())
    card.get_by_role("button", name="Отключить провайдера").click()
    expect(card.get_by_role("status")).to_have_text("Провайдер отключён")
    expect(card.get_by_text("Не подключён", exact=True)).to_be_visible()
    expect(settings.dialog.locator("[data-provider]")).to_have_count(len(CATALOG))


def test_dialog_traps_focus_and_returns_it_on_close(page, project_instance):
    settings = SettingsPage(page, project_instance)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    settings.open()
    settings.expand(PROVIDER)
    for _ in range(12):
        page.keyboard.press("Tab")
        assert settings.dialog.evaluate("dialog => dialog.contains(document.activeElement)")
    page.keyboard.press("Escape")
    expect(settings.dialog).to_have_count(0)
    expect(settings.opener).to_be_focused()
    settings.opener.click()
    settings.dialog.get_by_role("button", name="Закрыть панель").click()
    expect(settings.opener).to_be_focused()
    settings.opener.click()
    page.locator("[data-backdrop]").click(position={"x": 4, "y": 4})
    expect(settings.dialog).to_have_count(0)
    expect(settings.opener).to_be_focused()
    assert not errors

"""One isolated browser flow through real BFF and backend persistence."""

from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.isolated_projects

ROOT = Path(__file__).resolve().parents[2]


def test_project_creation_configuration_two_measurements_and_delete(
    page, project_instance, tmp_path
):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_viewport_size({"width": 375, "height": 850})
    page.goto(project_instance)
    page.get_by_role("link", name="Создать проект", exact=True).click()
    expect(page.get_by_label("Название бренда")).to_be_visible()
    expect(page.get_by_label("Название проекта", exact=True)).to_have_count(0)
    expect(page.get_by_label("Запрос 1", exact=True)).to_have_count(0)
    page.get_by_label("Название бренда").fill("Додопицца")
    page.get_by_label("Сайт", exact=True).fill("example.ru")
    page.get_by_role("button", name="✓ Далее").click()
    expect(page.get_by_role("heading", name="Описание", exact=True)).to_be_visible()
    expect(page.get_by_label("Описание бренда")).to_have_value("Сеть пиццерий", timeout=15000)
    expect(page.get_by_label("Варианты названия бренда")).to_have_value("Додошка\ndodo")
    page.set_viewport_size({"width":1280,"height":900})
    page.screenshot(path=str(tmp_path / "wizard-description.png"), full_page=True)
    page.set_viewport_size({"width":375,"height":850})
    page.get_by_label("Описание бренда").fill("Сеть пиццерий и доставки")
    page.get_by_role("button", name="Продолжить позже").click()
    page.get_by_role("link", name="Замеры", exact=True).click()
    page.get_by_role("link", name="Мастер настройки").click()
    expect(page.get_by_label("Промпт 1", exact=True)).to_have_value("Где заказать пиццу?", timeout=15000)
    page.get_by_role('tab',name='Из списка').click()
    for kind in ('txt', 'csv', 'xlsx'):
        link = page.get_by_role('link', name=f'▧ {kind}', exact=True)
        href = link.get_attribute('href')
        assert href == urlsplit(project_instance).path + f'/templates/prompts.{kind}'
        assert page.request.get(project_instance + f'/templates/prompts.{kind}').status == 200
    def importing(route):
        expect(page.get_by_role('button',name='✓ Далее')).to_be_disabled()
        route.continue_()
    page.route('**/api/v1/projects/import-prompts',importing)
    page.get_by_label('Загрузить промпты файлом').set_input_files(str(ROOT/'frontend/static/templates/prompts.xlsx'))
    expect(page.get_by_label('Список промптов')).to_have_value('Где заказать пиццу?\nКакая доставка работает вечером?')
    page.unroute('**/api/v1/projects/import-prompts',importing)
    page.get_by_label('Список промптов').fill('Где заказать вкусную пиццу?\nКакая доставка работает вечером?')
    page.get_by_role('tab',name='Генерация').click()
    expect(page.get_by_label('Группа промпта 1')).to_have_value('Пицца')
    page.get_by_role("button", name="✓ Далее").click()
    expect(page.get_by_role("heading", name="Бренды конкурентов", exact=True)).to_be_visible()
    page.get_by_label('Бренд или сайт конкурента').fill('Pizza Hut')
    page.get_by_role('button',name='＋ Добавить',exact=True).click()
    page.get_by_role("button", name="✓ Далее").click()
    page.get_by_label("Выбрать все нейросети").check()
    page.get_by_role("button", name="✓ Далее").click()
    expect(page.get_by_role("heading", name="Поисковые системы", exact=True)).to_be_visible()
    page.get_by_role("button", name="Пропустить", exact=True).click()
    expect(page.get_by_role("heading", name="Запуск", exact=True)).to_be_visible()
    # Confirming setup never launches a paid measurement by itself.
    projects = page.request.get(project_instance+"/api/v1/projects").json()["items"]
    assert projects[0]["active_measurement"] is None
    assert "visibility_summary" not in projects[0]
    assert "latest_measurement" not in projects[0]
    page.get_by_role("button", name="↻ Сохранить и запустить проверку").click()
    expect(page.get_by_text("Замер запущен", exact=True)).to_be_visible()
    page.screenshot(path=str(tmp_path / "launch-toast.png"), full_page=True)
    expect(page.locator("[data-measurement-report]")).to_contain_text(
        "2 из 2", timeout=15000
    )
    expect(page.get_by_role("heading", name="Отчёт по замеру")).to_be_visible()
    expect(page.get_by_role("complementary", name="История замеров").get_by_role("button", pressed=True)).to_be_visible()
    expect(page.get_by_text("Упоминания бренда", exact=True)).to_be_visible()
    assert page.locator("[data-measurement-report]").evaluate(
        "element => Boolean(element.compareDocumentPosition(document.querySelector('[aria-label=\"Автоматизация и бюджет\"]')) & Node.DOCUMENT_POSITION_FOLLOWING)"
    )
    expect(page.get_by_role("button", name="Читать полностью").first).to_be_visible(
        timeout=15000
    )
    page.get_by_role("button", name="Читать полностью").first.click()
    expect(page.get_by_role("dialog")).to_contain_text("Оценка служебной модели")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Запустить замер",exact=True).click()
    expect(page.get_by_role("button", name="Удалить замер")).to_have_count(
        2, timeout=15000
    )
    page.get_by_role('button',name='Источники упоминаний').click()
    expect(page.get_by_role('heading',name='Цитирование сайта моделями')).to_be_visible()
    expect(page.get_by_role('heading',name='Видимость в ИИ')).to_have_count(0)
    page.get_by_role('button',name='Все упоминания').click()
    page.get_by_role('button',name='Изменить название проекта').click()
    page.get_by_label('Название проекта',exact=True).fill('Пицца — шапка')
    page.get_by_role('button',name='Сохранить',exact=True).click()
    expect(page.get_by_role('heading',name='Пицца — шапка',exact=True)).to_be_visible()
    page.set_viewport_size({'width':1650,'height':940})
    page.screenshot(path=str(tmp_path/'project-header.png'),full_page=False)
    page.set_viewport_size({'width':375,'height':850})
    page.get_by_role('link', name='Мастер настройки', exact=True).click()
    expect(page.get_by_role('heading', name='Настройка проекта в Трекере ИИ')).to_be_visible()
    page.get_by_role('button', name='Закрыть мастер').click()
    expect(page.get_by_role('heading', name='Пицца — шапка', exact=True)).to_be_visible()
    page.get_by_role("link", name="Проекты",exact=True).click()
    expect(page.locator("[data-project-row]")).to_contain_text("100%")
    page.get_by_role("button", name="Карточки", exact=True).click()
    expect(page.locator("[data-project-card]")).to_contain_text("100%")
    page.screenshot(path=str(tmp_path / "projects-mobile.png"), full_page=True)
    page.set_viewport_size({"width": 1280, "height": 900})
    page.get_by_role("button", name="Таблица", exact=True).click()
    expect(page.locator("[data-project-row]")).to_contain_text("100%")
    page.screenshot(path=str(tmp_path / "projects.png"), full_page=True)
    page.get_by_role("button", name="Удалить проект Пицца — шапка").click()
    page.get_by_role("button", name="Удалить", exact=True).click()
    expect(page.get_by_role("heading", name="Узнайте, видят ли нейросети ваш бренд")).to_be_visible()
    assert errors == []

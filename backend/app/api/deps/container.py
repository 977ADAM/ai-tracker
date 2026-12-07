"""The composition root: one `Container` of services per application instance.

Nothing here knows about HTTP. Every collaborator is built once, injected where
it is shared, and passed explicitly where a run needs its own instance, so the
whole object graph of the application can be assembled — and replaced in tests —
without starting a server.

The application is an AI tracker: a company is one project, and every durable
row (a measurement snapshot) belongs to that project in one PostgreSQL database.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import httpx

from app.core.config import Settings
from app.db.analytics import AnalyticsRepository
from app.db.api_usage import ApiUsageRepository
from app.db.budgets import BudgetRepository
from app.db.connections import ConnectionRepository
from app.db.measurements import MeasurementRepository
from app.db.pricing import PricingRepository
from app.db.projects import ProjectRepository
from app.db.prompt_executions import PromptExecutionRepository
from app.db.prompt_analytics import PromptAnalyticsRepository
from app.db.provider_catalog import CatalogRepository
from app.db.schedules import ScheduleRepository
from app.db.search_settings import SearchSettingsRepository
from app.db.secrets import KeyringSecrets, SecretStore
from app.db.seo_settings import SeoSettingsRepository
from app.db.usage_reports import UsageReportRepository
from app.domain.providers import ProviderFactory
from app.domain.search import SearchGateway
from app.integrations.seo_answer import build_seo_answer_provider
from app.service.analytics import AnalyticsService
from app.service.api_usage import UsageTracker
from app.service.config import ConfigService
from app.service.connections import ConnectionService, catalog_connection
from app.service.measurement_limits import MeasurementLimits
from app.service.measurements import MeasurementService
from app.service.project_generation import ProjectGenerationService
from app.service.projects import ProjectService
from app.service.prompt_executions import PromptExecutionService
from app.service.prompt_execution_worker import PromptExecutionWorker
from app.service.prompt_runtime import PromptRuntime
from app.service.provider_settings import ProviderSettingsService
from app.service.schedule_settings import ScheduleSettingsService
from app.service.scheduler import Scheduler
from app.service.search import SearchService
from app.service.search_settings import SearchSettingsService
from app.service.seo_settings import SeoSettingsService

CONNECT_TIMEOUT = 20
READ_TIMEOUT = 60


@dataclass(frozen=True)
class Container:
    """Everything the routers need, built once per app instance."""

    settings: Settings
    repository: ConnectionRepository
    connections: ConnectionService
    provider_settings: ProviderSettingsService
    config: ConfigService
    search: SearchService
    search_settings: SearchSettingsService
    search_client: httpx.AsyncClient
    seo_settings: SeoSettingsService
    projects: ProjectService
    project_generation: ProjectGenerationService
    measurements: MeasurementService
    scheduler: Scheduler
    schedules: ScheduleSettingsService
    pricing: PricingRepository
    usage_reports: UsageReportRepository
    budgets: BudgetRepository
    analytics: AnalyticsService
    prompt_analytics: PromptAnalyticsRepository
    prompt_executions: PromptExecutionService
    prompt_runtime: PromptRuntime


def build_container(
    settings: Settings,
    *,
    repository: ConnectionRepository | None = None,
    catalog_repository: CatalogRepository | None = None,
    secrets: SecretStore | None = None,
    provider_factory: ProviderFactory | None = None,
    search_gateway: SearchGateway | None = None,
    search_settings_repository: SearchSettingsRepository | None = None,
    seo_settings_repository: SeoSettingsRepository | None = None,
    seo_settings_service: SeoSettingsService | None = None,
) -> Container:
    """Assemble the services of one application; every collaborator is injectable."""
    usage = UsageTracker(ApiUsageRepository(settings.database_url))
    secret_store = secrets or KeyringSecrets()
    catalog = catalog_repository or CatalogRepository(
        Path(settings.config_dir), secret_store, service_name=settings.service_name,
    )
    if repository is None:
        repository = ConnectionRepository(
            Path(settings.config_dir),
            secret_store,
            service_name=settings.service_name,
            catalog=catalog,
            catalog_connection=catalog_connection,
        )
    if search_settings_repository is None:
        search_settings_repository = SearchSettingsRepository(
            Path(settings.config_dir), secret_store,
            env_api_key=settings.yandex_search_api_key,
            env_folder_id=settings.yandex_search_folder_id,
            service_name=settings.service_name,
        )
    search_client = httpx.AsyncClient(
        follow_redirects=False,
        timeout=httpx.Timeout(connect=CONNECT_TIMEOUT, read=READ_TIMEOUT, write=CONNECT_TIMEOUT, pool=CONNECT_TIMEOUT),
    )
    connections = ConnectionService(repository, settings)
    # One PostgreSQL database holds every durable row. Its schema is created and
    # changed by the Alembic CLI (`uv run alembic upgrade head`), never here.
    search = SearchService(None)
    search_settings = SearchSettingsService(
        search_settings_repository, search, search_client, gateway_override=search_gateway,
    )
    if seo_settings_repository is None:
        seo_settings_repository = SeoSettingsRepository(
            Path(settings.config_dir),
            secret_store,
            env_endpoint=settings.seo_llm_endpoint,
            env_model=settings.seo_llm_model,
            env_api_key=settings.seo_llm_api_key,
            service_name=settings.service_name,
        )
    if seo_settings_service is None:
        # The service-LLM settings service shares the app's HTTP client and
        # resolves its values lazily, so a settings change is visible to the
        # next measurement or generation request.
        seo_settings_service = SeoSettingsService(seo_settings_repository, search_client, usage)

    project_repository = ProjectRepository(settings.database_url)
    measurement_repository = MeasurementRepository(settings.database_url)
    measurements = MeasurementService(
        measurement_repository, project_repository, connections, seo_settings_service,
        search_settings,
        lambda snapshot, key: build_seo_answer_provider(snapshot, key, settings, text_factory=provider_factory),
        max_active=settings.measurement_max_active,
        usage=usage,
        parallel_models=settings.measurement_parallel_models,
        model_timeout=settings.measurement_model_timeout,
        sentiment_timeout=settings.measurement_sentiment_timeout,
        search_timeout=settings.measurement_search_timeout,
        limits=MeasurementLimits(
            models=settings.measurement_global_models,
            per_connection=settings.measurement_per_connection,
            sentiment=settings.measurement_global_sentiment,
            search=settings.measurement_global_search,
            rates=settings.measurement_rates,
        ),
    )
    projects = ProjectService(project_repository, measurement_repository, connections, search_settings)
    schedule_repository = ScheduleRepository(settings.database_url)
    prompt_repository = PromptExecutionRepository(settings.database_url)
    prompt_service = PromptExecutionService(prompt_repository, project_repository, measurements.prepare_start)
    prompt_runtime = PromptRuntime(PromptExecutionWorker.from_measurements(prompt_repository, measurements),
                                   enabled=settings.prompt_execution_enabled)
    return Container(
        settings=settings,
        repository=repository,
        connections=connections,
        provider_settings=ProviderSettingsService(catalog, usage),
        config=ConfigService(Path(settings.config_dir)),
        search=search,
        search_settings=search_settings,
        search_client=search_client,
        seo_settings=seo_settings_service,
        projects=projects,
        project_generation=ProjectGenerationService(project_repository, seo_settings_service, usage),
        measurements=measurements,
        scheduler=Scheduler(schedule_repository, measurements,
                            enabled=settings.scheduler_enabled,
                            prompt_runtime=prompt_runtime if settings.prompt_execution_enabled else None),
        pricing=PricingRepository(settings.database_url),
        usage_reports=UsageReportRepository(settings.database_url),
        budgets=BudgetRepository(settings.database_url),
        analytics=AnalyticsService(AnalyticsRepository(settings.database_url)),
        prompt_analytics=PromptAnalyticsRepository(settings.database_url),
        prompt_executions=prompt_service,
        prompt_runtime=prompt_runtime,
        schedules=ScheduleSettingsService(schedule_repository, enabled=settings.scheduler_enabled),
    )

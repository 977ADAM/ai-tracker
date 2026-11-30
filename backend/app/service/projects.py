"""Project settings and dashboard summaries from saved measurements."""

from app.domain.projects import normalize_project


class ProjectService:
    def __init__(self, repository, measurements, connections):
        self.repository, self.measurements, self.connections = (
            repository,
            measurements,
            connections,
        )

    def create(self, payload):
        p = normalize_project(payload)
        for id in p["connection_ids"]:
            self.connections.require(id)
        return self.repository.create(p)

    def update(self, id, payload, expected_revision: int | None = None):
        p = normalize_project(payload)
        for connection_id in p["connection_ids"]:
            self.connections.require(connection_id)
        return self.repository.update(id, p, expected_revision=expected_revision)

    def get(self, id):
        return self.repository.get(id)

    def list_page(self, cursor=None, limit=20):
        result = self.repository.list_page(cursor, limit)
        items = result["items"]
        measurements = self.measurements.dashboard_measurements([p["id"] for p in items])
        names = {}
        if any(p["connection_ids"] for p in items):
            for connection in self.connections.all():
                names.setdefault(connection.id, connection.name)
        for p in items:
            reports = measurements.get(p["id"], {})
            p["latest_measurement"] = reports.get("completed")
            p["active_measurement"] = reports.get("running")
            p["connections"] = [
                {"connection_id": id, "name": names.get(id, "Удалённая модель")}
                for id in p["connection_ids"]
            ]
        return result

    def delete(self, id):
        self.repository.delete(id)

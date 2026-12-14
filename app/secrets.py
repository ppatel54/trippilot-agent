# Copyright 2026 TripPilot Contributors
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Secure secret management backed by Google Cloud Secret Manager.

Zero API keys or credentials are hardcoded anywhere in this codebase.
In GCP mode, secrets are fetched dynamically from Secret Manager via ADC /
Workload Identity. In local development mode, environment variables provide a
fallback while keeping `.env` strictly gitignored.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Protocol


class SecretRetrievalError(RuntimeError):
    """Raised when a required secret cannot be resolved securely."""


class SecretBackend(Protocol):
    """Protocol for pluggable secret backends."""

    def access_secret(self, secret_id: str, version: str = "latest") -> str | None:
        """Return the secret value or None if unavailable."""


class GoogleCloudSecretManagerBackend:
    """Fetches secrets from Google Cloud Secret Manager."""

    def __init__(self, project_id: str) -> None:
        self._project_id = project_id
        self._client = None

    def _get_client(self):
        if self._client is None:
            from google.cloud import secretmanager

            self._client = secretmanager.SecretManagerServiceClient()
        return self._client

    def access_secret(self, secret_id: str, version: str = "latest") -> str | None:
        client = self._get_client()
        resource_name = (
            f"projects/{self._project_id}/secrets/{secret_id}/versions/{version}"
        )
        response = client.access_secret_version(request={"name": resource_name})
        return response.payload.data.decode("utf-8").strip()


class SecretProvider:
    """Resolves runtime secrets with GCP Secret Manager first and env fallback."""

    def __init__(
        self,
        *,
        project_id: str | None = None,
        enable_gcp_secret_manager: bool = False,
        backend: SecretBackend | None = None,
    ) -> None:
        self._project_id = project_id or os.environ.get("GOOGLE_CLOUD_PROJECT")
        self._enable_gcp = enable_gcp_secret_manager
        self._backend = backend

    def _resolve_backend(self) -> SecretBackend | None:
        if self._backend is not None:
            return self._backend
        if self._enable_gcp and self._project_id:
            self._backend = GoogleCloudSecretManagerBackend(self._project_id)
            return self._backend
        return None

    def get_secret(
        self,
        secret_id: str,
        *,
        env_var: str | None = None,
        version: str = "latest",
        required: bool = False,
    ) -> str | None:
        """Fetch a secret from Secret Manager or local environment fallback.

        Args:
            secret_id: Secret Manager secret name (e.g. ``trippilot-partner-token``).
            env_var: Optional environment variable name for local development.
            version: Secret version identifier (defaults to ``latest``).
            required: If True, raise ``SecretRetrievalError`` when missing.

        Returns:
            The resolved secret string, or ``None`` if optional and unset.
        """
        backend = self._resolve_backend()
        if backend is not None:
            try:
                value = backend.access_secret(secret_id, version=version)
                if value:
                    return value
            except Exception as exc:
                if required and not (env_var and os.environ.get(env_var)):
                    raise SecretRetrievalError(
                        f"Unable to read secret '{secret_id}' from Secret Manager: {exc}"
                    ) from exc

        lookup_env = env_var or secret_id.upper().replace("-", "_")
        env_value = os.environ.get(lookup_env)
        if env_value:
            return env_value.strip()

        if required:
            raise SecretRetrievalError(
                f"Required secret '{secret_id}' not found in Secret Manager "
                f"or environment variable '{lookup_env}'."
            )
        return None


@lru_cache(maxsize=1)
def get_secret_provider() -> SecretProvider:
    """Return the process-wide SecretProvider configured from the environment."""
    enable_gcp = os.environ.get("ENABLE_GCP_SECRET_MANAGER", "false").lower() in {
        "1",
        "true",
        "yes",
    }
    return SecretProvider(
        project_id=os.environ.get("GOOGLE_CLOUD_PROJECT"),
        enable_gcp_secret_manager=enable_gcp,
    )

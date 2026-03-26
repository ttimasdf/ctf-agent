"""Pydantic Settings — credentials from .env file + environment variables."""

from __future__ import annotations

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # CTFd
    ctfd_url: str = "http://localhost:8000"
    ctfd_user: str = "admin"
    ctfd_pass: str = "admin"
    ctfd_token: str = ""

    # API Keys
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""

    # Codex backend (overrides OPENAI_API_KEY / OPENAI_BASE_URL for codex app-server)
    codex_api_key: str = ""
    codex_base_url: str = ""
    codex_service_tier: str = "fast"

    # Provider-specific (optional, for Bedrock/Azure/Zen fallback)
    aws_region: str = "us-east-1"
    aws_bearer_token: str = ""
    azure_openai_endpoint: str = ""
    azure_openai_api_key: str = ""
    opencode_zen_api_key: str = ""

    # Infra
    sandbox_image: str = "ctf-sandbox"
    container_runtime: str = "docker"  # "docker" or "podman"
    podman_socket: str = ""            # e.g. unix:///run/user/1000/podman/podman.sock
    max_concurrent_challenges: int = 10
    max_attempts_per_challenge: int = 3
    container_memory_limit: str = "16g"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8", "extra": "ignore"}

    def codex_env(self) -> dict[str, str]:
        """Return an environment dict for `codex app-server` subprocesses.

        Inherits the current process environment, then overlays OPENAI_API_KEY
        and OPENAI_BASE_URL when the codex-specific settings are provided.
        """
        import os
        env = os.environ.copy()
        if self.codex_api_key:
            env["OPENAI_API_KEY"] = self.codex_api_key
        if self.codex_base_url:
            env["OPENAI_BASE_URL"] = self.codex_base_url
        return env

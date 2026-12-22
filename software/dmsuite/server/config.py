"""Settings for the DM suite, read from DMSUITE_* environment variables or a .env file.

Campaign folders hold the owner's private material, so a campaign root inside this public
repository is refused. The only exception is the bundled demo campaigns folder, which holds
invented, generic content used by tests and the verify skill.
"""
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
DEMO_ROOT = (Path(__file__).resolve().parents[1] / "demo_campaigns").resolve()


def is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DMSUITE_", env_file=".env", env_file_encoding="utf-8",
                                      extra="ignore")

    @classmethod
    def settings_customise_sources(cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings):
        """Only DMSUITE_ lines of `.env`. The Facets app shares the file, and pydantic took its PORT and DATA_DIR
        for this app's, even over DMSUITE_PORT."""
        ours = settings_cls.model_config["env_prefix"].lower()
        dotenv_settings.env_vars = {k: v for k, v in dotenv_settings.env_vars.items() if k.lower().startswith(ours)}
        return init_settings, env_settings, dotenv_settings, file_secret_settings

    host: str = "127.0.0.1"
    port: int = 8100
    debug: bool = False
    external_url: str = ""
    data_dir: Path = Path.home() / ".local" / "share" / "dmsuite"
    campaign_roots: list[Path] = []
    token_hours: int = 12
    login_rate_limit: str = "5/minute"
    bcrypt_rounds: int = 12
    static_dir: Path = Path(__file__).resolve().parent / "static"
    backup_dir: Path | None = None       # where daily backups go; unset, `dmsuite-backups` beside the data folder;
                                         # empty, none are taken (T5.7, T7.11)
    backup_keep: int = 7                 # how many daily backups to keep
    render_timeout: float = 600          # seconds a map render may take (T5.1)
    render_memory_mb: int = 4096         # address-space limit for a render; 0 for none

    @field_validator("campaign_roots")
    @classmethod
    def _outside_the_public_repo(cls, roots: list[Path]) -> list[Path]:
        out = []
        for root in roots:
            real = root.resolve()
            if is_inside(real, REPO_ROOT) and real != DEMO_ROOT:
                raise ValueError(f"campaign root {root} is inside the public repo ({REPO_ROOT}); "
                                 "private campaigns must live outside it")
            out.append(real)
        return out

    @field_validator("backup_dir", mode="before")
    @classmethod
    def _empty_means_none(cls, d):
        return None if isinstance(d, str) and not d.strip() else d

    @model_validator(mode="after")
    def _backups_by_default(self):
        if "backup_dir" not in self.model_fields_set:
            d = (self.data_dir.parent / "dmsuite-backups").resolve()
            self.backup_dir = None if is_inside(d, REPO_ROOT) else d
        return self

    @field_validator("backup_dir")
    @classmethod
    def _backups_outside_the_repo(cls, d: Path | None) -> Path | None:
        if d is not None and is_inside(d.resolve(), REPO_ROOT):
            raise ValueError(f"backup folder {d} is inside the public repo ({REPO_ROOT}); keep backups outside it")
        return d.resolve() if d is not None else None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "dmsuite.db"

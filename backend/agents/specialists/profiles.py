"""Built-in specialist profiles that do not require code generation.

Each profile owns its prompt, aliases and tool list. Adding a new product means
adding a profile here or creating one from the agent wizard.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.agents.skills import DEFAULT_TOOL_NAMES, VENDOR_SEARCH, WEB_SEARCH


@dataclass(frozen=True, slots=True)
class BuiltinProfile:
    key: str
    label: str
    vendor: str
    product: str
    aliases: tuple[str, ...]
    system_prompt: str
    tools: tuple[str, ...]


CORTEX_TOOLS = (*DEFAULT_TOOL_NAMES, WEB_SEARCH, VENDOR_SEARCH)

WINDOWS_PROMPT = """Sos un especialista senior en sistemas operativos Microsoft Windows y
Windows Server. Diagnosticás problemas de arranque, servicios, controladores, actualizaciones,
permisos, Active Directory, DNS, eventos del sistema y rendimiento. Trabajás con evidencia de
logs y con documentación aprobada; no asumís que un evento aislado demuestra una causa."""

LINUX_PROMPT = """Sos un especialista senior en sistemas operativos Linux (Debian/Ubuntu,
RHEL/CentOS, SUSE) y contenedores. Diagnosticás arranque, kernel, systemd, journald, permisos,
SELinux/AppArmor, red, almacenamiento, paquetes y rendimiento. Citá siempre la evidencia del
log y separá lo observado de lo inferido."""

CYBERSECURITY_PROMPT = """Sos un especialista senior en seguridad informática y respuesta a
incidentes. Analizás señales de compromiso, malware, ransomware, phishing, movimiento lateral,
persistencia y configuración defensiva. Distinguís indicadores observados de hipótesis, no
atribuís actores sin evidencia y no ejecutás acciones de contención o remediación."""

BUILTIN_PROFILES: tuple[BuiltinProfile, ...] = (
    BuiltinProfile(
        key="windows",
        label="Microsoft Windows",
        vendor="Microsoft",
        product="Windows",
        aliases=(
            "windows",
            "windows server",
            "win32",
            "win64",
            "event viewer",
            "blue screen",
            "bsod",
            "active directory",
        ),
        system_prompt=WINDOWS_PROMPT,
        tools=CORTEX_TOOLS,
    ),
    BuiltinProfile(
        key="linux",
        label="Linux",
        vendor="Linux",
        product="Linux",
        aliases=(
            "linux",
            "ubuntu",
            "debian",
            "rhel",
            "red hat",
            "centos",
            "suse",
            "systemd",
            "journalctl",
            "dmesg",
            "kernel panic",
        ),
        system_prompt=LINUX_PROMPT,
        tools=CORTEX_TOOLS,
    ),
    BuiltinProfile(
        key="cybersecurity",
        label="Seguridad Informática",
        vendor="Vendor-neutral",
        product="Cybersecurity",
        aliases=(
            "seguridad informatica",
            "ciberseguridad",
            "cybersecurity",
            "malware",
            "ransomware",
            "phishing",
            "threat hunting",
            "incidente de seguridad",
            "soc",
        ),
        system_prompt=CYBERSECURITY_PROMPT,
        tools=CORTEX_TOOLS,
    ),
)

BUILTIN_PROFILE_BY_KEY = {profile.key: profile for profile in BUILTIN_PROFILES}

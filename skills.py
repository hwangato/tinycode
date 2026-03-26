"""
Skills: Reusable procedural knowledge injection for AI agents.

Compatible with the skills.sh ecosystem (SKILL.md + YAML frontmatter).

Skill structure:
  skill-name/
    SKILL.md        # Core instructions (required)
    scripts/        # Helper scripts (optional)
    reference.md    # Reference docs (optional)
    *.md            # Additional docs (optional)

Search order (project > global > builtin):
  .tinycode/skills/    # Project-level
  ~/.tinycode/skills/  # Global
  skills/              # Builtin (in repo)

Usage:
  /skill-name [args]   # Invoke a skill as slash command
  /skill-add owner/repo  # Install from GitHub
  /skill-list          # List installed skills
  /skill-remove name   # Remove a skill
"""

import re
import os
import shutil
import subprocess
from pathlib import Path
from typing import Optional

# Skill directories (priority order)
PROJECT_SKILLS_DIR = Path(".tinycode/skills")
GLOBAL_SKILLS_DIR = Path.home() / ".tinycode" / "skills"
BUILTIN_SKILLS_DIR = Path(__file__).parent / "skills"

SKILL_DIRS = [PROJECT_SKILLS_DIR, GLOBAL_SKILLS_DIR, BUILTIN_SKILLS_DIR]


class Skill:
    """Represents a loaded skill."""

    def __init__(self, name: str, description: str, body: str,
                 skill_dir: Path, scripts: list[str] = None,
                 references: list[tuple[str, str]] = None):
        self.name = name
        self.description = description
        self.body = body
        self.skill_dir = skill_dir
        self.scripts = scripts or []
        self.references = references or []

    def full_content(self) -> str:
        """Build the full skill content for injection."""
        parts = [f"<skill name=\"{self.name}\">", self.body]

        # Append reference docs
        for ref_name, ref_content in self.references:
            parts.append(f"\n<reference file=\"{ref_name}\">\n{ref_content}\n</reference>")

        # List available scripts
        if self.scripts:
            parts.append("\n<available-scripts>")
            parts.append(f"Scripts in: {self.skill_dir / 'scripts'}")
            for s in self.scripts:
                parts.append(f"  - {s}")
            parts.append("</available-scripts>")

        parts.append("</skill>")
        return "\n".join(parts)


class SkillLoader:
    """Loads and manages skills from multiple directories."""

    def __init__(self, dirs: list[Path] = None):
        self.skills: dict[str, Skill] = {}
        self._dirs = dirs or SKILL_DIRS
        self.reload()

    def reload(self):
        """(Re)scan all skill directories. Later dirs don't override earlier ones."""
        self.skills.clear()
        # Reverse so earlier dirs (higher priority) override later ones
        for skill_dir in reversed(self._dirs):
            if not skill_dir.exists():
                continue
            for entry in sorted(skill_dir.iterdir()):
                if not entry.is_dir():
                    continue
                skill_md = entry / "SKILL.md"
                if not skill_md.exists():
                    # Also check if entry itself is a symlink to a dir with SKILL.md
                    if entry.is_symlink():
                        target = entry.resolve()
                        skill_md = target / "SKILL.md"
                        if not skill_md.exists():
                            continue
                    else:
                        continue
                self._load_one(entry, skill_md)

    def _load_one(self, skill_dir: Path, skill_md: Path):
        """Load a single skill from its directory."""
        try:
            text = skill_md.read_text()
        except Exception:
            return

        meta, body = self._parse_frontmatter(text)
        name = meta.get("name", skill_dir.name)

        # Skip internal skills unless env var set
        if meta.get("metadata.internal") == "true":
            if not os.getenv("INSTALL_INTERNAL_SKILLS"):
                return

        # Scan scripts/
        scripts = []
        scripts_dir = skill_dir / "scripts"
        if scripts_dir.exists():
            scripts = [f.name for f in sorted(scripts_dir.iterdir()) if f.is_file()]

        # Scan reference docs (*.md files other than SKILL.md)
        references = []
        for md_file in sorted(skill_dir.glob("*.md")):
            if md_file.name == "SKILL.md":
                continue
            try:
                ref_content = md_file.read_text()
                # Truncate very large references
                if len(ref_content) > 20_000:
                    ref_content = ref_content[:20_000] + "\n... (truncated)"
                references.append((md_file.name, ref_content))
            except Exception:
                pass

        self.skills[name] = Skill(
            name=name,
            description=meta.get("description", "No description"),
            body=body,
            skill_dir=skill_dir.resolve(),
            scripts=scripts,
            references=references,
        )

    @staticmethod
    def _parse_frontmatter(text: str) -> tuple[dict, str]:
        match = re.match(r"^---\n(.*?)\n---\n(.*)", text, re.DOTALL)
        if not match:
            return {}, text
        meta = {}
        for line in match.group(1).strip().splitlines():
            if ":" in line:
                key, val = line.split(":", 1)
                meta[key.strip()] = val.strip()
        return meta, match.group(2).strip()

    # ── Public API ────────────────────────────────────────────

    def get_descriptions(self) -> str:
        """Short descriptions for system prompt."""
        if not self.skills:
            return "  (no skills installed)"
        lines = []
        for name, skill in sorted(self.skills.items()):
            desc = skill.description
            if len(desc) > 80:
                desc = desc[:77] + "..."
            lines.append(f"  - /{name}: {desc}")
        return "\n".join(lines)

    def get_content(self, name: str) -> str:
        """Full content on demand (via load_skill tool)."""
        skill = self.skills.get(name)
        if not skill:
            available = ", ".join(sorted(self.skills.keys())) if self.skills else "none"
            return f"Error: Unknown skill '{name}'. Available: {available}"
        return skill.full_content()

    def invoke(self, name: str, args: str = "") -> Optional[str]:
        """Invoke a skill as a slash command. Returns content to inject, or None if not found."""
        skill = self.skills.get(name)
        if not skill:
            return None
        content = skill.full_content()
        if args:
            content += f"\n\nUser request: {args}"
        return content

    def list_names(self) -> list[str]:
        return sorted(self.skills.keys())

    def has_skill(self, name: str) -> bool:
        return name in self.skills

    # ── Install / Remove ──────────────────────────────────────

    def install(self, source: str, global_install: bool = False) -> str:
        """Install skill(s) from a GitHub repo or local path.

        source can be:
          - owner/repo (GitHub shorthand)
          - https://github.com/owner/repo
          - /local/path
        """
        target_dir = GLOBAL_SKILLS_DIR if global_install else PROJECT_SKILLS_DIR
        target_dir.mkdir(parents=True, exist_ok=True)

        # Determine if it's a local path
        local_path = Path(source)
        if local_path.exists() and local_path.is_dir():
            return self._install_from_local(local_path, target_dir)

        # GitHub shorthand: owner/repo
        if "/" in source and not source.startswith("http"):
            source = f"https://github.com/{source}"

        # Clone repo to temp, then copy skill dirs
        return self._install_from_git(source, target_dir)

    def _install_from_git(self, url: str, target_dir: Path) -> str:
        """Clone a git repo and install all skills found in it."""
        import tempfile

        tmp = Path(tempfile.mkdtemp())
        try:
            result = subprocess.run(
                ["git", "clone", "--depth", "1", url, str(tmp / "repo")],
                capture_output=True, text=True, timeout=60,
            )
            if result.returncode != 0:
                return f"Error: git clone failed: {result.stderr.strip()}"

            repo_dir = tmp / "repo"
            return self._install_from_local(repo_dir, target_dir)
        except subprocess.TimeoutExpired:
            return "Error: git clone timed out"
        except Exception as e:
            return f"Error: {e}"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _install_from_local(self, source_dir: Path, target_dir: Path) -> str:
        """Install skill directories from a local path."""
        installed = []

        # Check if source_dir itself is a skill
        if (source_dir / "SKILL.md").exists():
            name = source_dir.name
            dest = target_dir / name
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(source_dir, dest, ignore=shutil.ignore_patterns(
                ".git", ".github", "__pycache__", "node_modules"
            ))
            installed.append(name)
        else:
            # Scan subdirectories for SKILL.md
            for entry in sorted(source_dir.iterdir()):
                if entry.is_dir() and (entry / "SKILL.md").exists():
                    name = entry.name
                    dest = target_dir / name
                    if dest.exists():
                        shutil.rmtree(dest)
                    shutil.copytree(entry, dest, ignore=shutil.ignore_patterns(
                        ".git", ".github", "__pycache__", "node_modules"
                    ))
                    installed.append(name)

        if not installed:
            return "Error: No skills found (no SKILL.md files in subdirectories)"

        # Reload skills
        self.reload()
        scope = "global" if target_dir == GLOBAL_SKILLS_DIR else "project"
        return f"Installed {len(installed)} skill(s) [{scope}]: {', '.join(installed)}"

    def remove(self, name: str) -> str:
        """Remove an installed skill."""
        # Search in project first, then global
        for skills_dir in [PROJECT_SKILLS_DIR, GLOBAL_SKILLS_DIR]:
            skill_path = skills_dir / name
            if skill_path.exists():
                shutil.rmtree(skill_path)
                self.reload()
                return f"Removed skill '{name}' from {skills_dir}"
            # Check for symlink
            if skill_path.is_symlink():
                skill_path.unlink()
                self.reload()
                return f"Removed skill '{name}' (symlink) from {skills_dir}"

        return f"Error: Skill '{name}' not found in project or global directory"


# ── Singleton ──
SKILL_LOADER = SkillLoader()

# ── Tool definition (load_skill still works for programmatic access) ──
SKILL_TOOL_DEFS = [
    {
        "name": "load_skill",
        "description": "Load a skill's full instructions by name. See system prompt for available skills.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Skill name to load"},
            },
            "required": ["name"],
        },
    },
]

SKILL_TOOL_HANDLERS = {
    "load_skill": lambda **kw: SKILL_LOADER.get_content(kw["name"]),
}

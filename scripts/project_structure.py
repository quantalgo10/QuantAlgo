"""
Project Structure Generator
Generates a text and Markdown report of the project structure.

Usage:
    python scripts/project_structure.py
"""

import os
from collections import defaultdict


def get_project_structure(directory, output_file="Project Structure.txt", md_output_file="Project Structure.md"):
    """Generate a text and Markdown report of the project structure."""

    file_count = defaultdict(int)
    folder_count = defaultdict(int)
    tree_lines: list[str] = []

    header_lines = [
        "Project Structure Report\n",
        "===================================\n",
        "- This report provides the directory structure of the project.\n",
        "- The .venv directory has been skipped.\n",
        "- The node_modules directory has been skipped.\n",
        "- Duplicate files and folders are listed at the end.\n",
        "===================================\n\n",
    ]

    # Directories to skip
    skip_dirs = {".venv", ".pytest_cache", "node_modules", ".git", "__pycache__", 
                 ".idea", ".vscode", ".mypy_cache", "htmlcov"}
    skip_files = {"project_structure.py", "Project Structure.txt", "Project Structure.md"}

    for root, dirs, files in os.walk(directory):
        # Skip noisy directories
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        files = [f for f in files if f not in skip_files]

        # Track duplicate folders
        folder_name = os.path.basename(root)
        folder_count[folder_name] += 1

        # Format directory structure
        level = root.replace(directory, "").count(os.sep)
        indent = "|   " * level + "|-- "
        tree_lines.append(f"{indent}{folder_name}/\n")

        sub_indent = "|   " * (level + 1) + "|-- "
        for file in files:
            file_count[file] += 1
            tree_lines.append(f"{sub_indent}{file}\n")

    # Prepare duplicate summaries
    duplicate_file_lines = [f"- {f} (found {c} times)\n" for f, c in file_count.items() if c > 1]
    duplicate_folder_lines = [f"- {f} (found {c} times)\n" for f, c in folder_count.items() if c > 1]

    # Write legacy text report
    with open(output_file, "w", encoding="utf-8") as f:
        f.writelines(header_lines)
        f.writelines(tree_lines)
        f.write("\nDuplicate Files:\n")
        f.writelines(duplicate_file_lines or ["- None\n"])
        f.write("\nDuplicate Folders:\n")
        f.writelines(duplicate_folder_lines or ["- None\n"])

    # Write Markdown report
    with open(md_output_file, "w", encoding="utf-8") as f_md:
        f_md.write("# Project Structure Report\n\n")
        f_md.write("## Structure\n\n```text\n")
        f_md.writelines(tree_lines)
        f_md.write("```\n\n## Duplicate Files\n\n")
        f_md.writelines(duplicate_file_lines or ["- None\n"])
        f_md.write("\n## Duplicate Folders\n\n")
        f_md.writelines(duplicate_folder_lines or ["- None\n"])

    print(f"Project structure saved to '{output_file}' and '{md_output_file}'")


if __name__ == "__main__":
    project_directory = os.getcwd()
    get_project_structure(project_directory)

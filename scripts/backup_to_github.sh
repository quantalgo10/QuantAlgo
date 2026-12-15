#!/usr/bin/env bash
# ============================================================
# QuantAlgo GitHub Backup Manager - Linux / Bash v1.0
# Converted from backup_to_github.ps1 v5.1
# Account: quantalgo10 | Main repository: QuantAlgo
# Usage: bash scripts/backup_to_github.sh
# ============================================================

set -Eeuo pipefail

GITHUB_USER="quantalgo10"
GITHUB_REPO="QuantAlgo"
GITHUB_URL="https://github.com/${GITHUB_USER}/${GITHUB_REPO}"
REPO_URL="https://github.com/${GITHUB_USER}/${GITHUB_REPO}.git"

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
cd "$PROJECT_ROOT"

RED=$'\033[0;31m'
GREEN=$'\033[0;32m'
YELLOW=$'\033[0;33m'
CYAN=$'\033[0;36m'
BLUE=$'\033[0;34m'
RESET=$'\033[0m'

pause_menu() {
    echo
    read -r -p "Press Enter to continue..." _
}

need_command() {
    if ! command -v "$1" >/dev/null 2>&1; then
        echo "${RED}[ERROR] Required command not found: $1${RESET}"
        return 1
    fi
}

check_git_repo() {
    if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        echo "${YELLOW}[INFO] Initializing Git repository on branch main...${RESET}"
        git init -b main
    fi
}

check_auth() {
    need_command git || return 1
    if ! command -v gh >/dev/null 2>&1; then
        echo "${RED}[ERROR] GitHub CLI (gh) is not installed.${RESET}"
        echo "Install with: sudo apt update && sudo apt install gh -y"
        return 1
    fi
    if ! gh auth status >/dev/null 2>&1; then
        echo "${RED}[ERROR] GitHub CLI is not authenticated.${RESET}"
        echo "Run: gh auth login"
        return 1
    fi
    gh auth setup-git >/dev/null 2>&1 || true
}

ensure_ignore_rules() {
    local ignore_file="$PROJECT_ROOT/.gitignore"
    touch "$ignore_file"
    local patterns=(
        '.env' '.env.*' '**/.env' '**/.env.*'
        '! .env.example'
        '__pycache__/' '*.py[cod]' '.pytest_cache/' '.mypy_cache/' '.ruff_cache/'
        '.venv/' 'venv/' 'node_modules/' '**/node_modules/'
        'frontend/dist/' '*.log' 'logs/' 'backups/'
        '*.dump' '*.sql' '*.sqlite' '*.sqlite3'
        '*.pem' '*.key' 'id_rsa' 'id_ed25519'
    )
    for pattern in "${patterns[@]}"; do
        # Do not add the illustrative exception with a leading space.
        [[ "$pattern" == '! .env.example' ]] && continue
        grep -Fqx -- "$pattern" "$ignore_file" || printf '%s\n' "$pattern" >> "$ignore_file"
    done
}

check_sensitive_staged_files() {
    local bad=0
    while IFS= read -r -d '' file; do
        case "$file" in
            .env|.env.*|*/.env|*/.env.*|*.pem|*.key|*/id_rsa|*/id_ed25519)
                printf '%s[BLOCKED] Sensitive-looking file staged: %s%s\n' "$RED" "$file" "$RESET"
                bad=1
                ;;
        esac
    done < <(git diff --cached --name-only -z)
    if (( bad )); then
        echo "${RED}[ERROR] Backup stopped. Unstage/remove sensitive files and check .gitignore.${RESET}"
        return 1
    fi
}

set_origin() {
    if git remote get-url origin >/dev/null 2>&1; then
        git remote set-url origin "$REPO_URL"
    else
        git remote add origin "$REPO_URL"
    fi
}

show_menu() {
    echo
    echo "${CYAN}============================================================${RESET}"
    echo "${CYAN}          GITHUB BACKUP - QUANTALGO (LINUX)${RESET}"
    echo "${CYAN}============================================================${RESET}"
    echo "  Account: ${GITHUB_USER} | Repository: ${GITHUB_REPO}"
    echo
    echo "${GREEN}  [1] Backup Now (Push to GitHub)${RESET}"
    echo "${YELLOW}  [2] View All Backups (History)${RESET}"
    echo "${YELLOW}  [3] View Changes in Each Backup${RESET}"
    echo "${YELLOW}  [4] Search Backups by Date${RESET}"
    echo "${YELLOW}  [5] View Specific Backup Details${RESET}"
    echo "${BLUE}  [6] Restore File from Old Backup${RESET}"
    echo "${CYAN}  [7] Show GitHub Repository URL${RESET}"
    echo
    echo "${BLUE}  [8] Create Private Timestamped Snapshot Repository${RESET}"
    echo "${BLUE}  [9] List Snapshot Repositories${RESET}"
    echo
    echo "  [0] Exit"
    echo
}

do_backup() {
    echo "${CYAN}Starting source-code backup...${RESET}"
    check_auth || return
    check_git_repo || return
    ensure_ignore_rules

    # Stage project changes. The staged-file safety check prevents common secrets
    # from being committed even if they were accidentally force-added.
    git add -A
    check_sensitive_staged_files || return

    echo
    echo "${YELLOW}Files staged for backup:${RESET}"
    git status --short | head -40 || true

    if [[ -z "$(git diff --cached --name-only)" ]]; then
        echo "${GREEN}[OK] No staged changes. Working tree is up to date.${RESET}"
    else
        local commit_msg
        commit_msg="QuantAlgo backup $(date '+%Y-%m-%d %H:%M:%S %z')"
        git config user.name >/dev/null 2>&1 || git config user.name "QuantAlgo"
        git config user.email >/dev/null 2>&1 || git config user.email "quantalgo1010@gmail.com"
        git commit -m "$commit_msg" || {
            echo "${RED}[ERROR] Commit failed.${RESET}"
            return
        }
    fi

    set_origin
    local branch
    branch="$(git branch --show-current)"
    [[ -n "$branch" ]] || branch="main"

    echo "${YELLOW}Pushing to ${GITHUB_USER}/${GITHUB_REPO}...${RESET}"
    if git push -u origin "HEAD:main"; then
        echo "${GREEN}============================================================${RESET}"
        echo "${GREEN}BACKUP COMPLETE${RESET}"
        echo "${GREEN}============================================================${RESET}"
        echo "Repository: ${GITHUB_URL}"
    else
        echo "${RED}[ERROR] Push failed.${RESET}"
        echo "Check repository access and whether GitHub's main branch has an unrelated initial commit."
        echo "No force-push was attempted. Resolve any history conflict safely before retrying."
    fi
}

view_all_backups() {
    check_git_repo || return
    echo "${CYAN}=== Recent backups ===${RESET}"
    git log --oneline --decorate -20
}

view_backup_changes() {
    check_git_repo || return
    echo "${CYAN}=== Backup history with file changes ===${RESET}"
    git log --stat -10
}

search_by_date() {
    check_git_repo || return
    local start_date end_date
    read -r -p "Start date (YYYY-MM-DD): " start_date
    read -r -p "End date (YYYY-MM-DD, Enter for same day): " end_date
    if [[ -z "$start_date" ]]; then
        echo "${RED}A start date is required.${RESET}"
        return
    fi
    if [[ -z "$end_date" ]]; then
        end_date="$(date -d "$start_date + 1 day" '+%Y-%m-%d')" || return
    fi
    git log --oneline --after="$start_date 00:00:00" --before="$end_date 23:59:59"
}

view_backup_details() {
    check_git_repo || return
    git log --oneline -10
    local commit_id show_code
    read -r -p "Commit ID (or Enter to cancel): " commit_id
    [[ -n "$commit_id" ]] || return
    git show --stat "$commit_id"
    read -r -p "Show full code changes? (y/N): " show_code
    [[ "$show_code" == "y" || "$show_code" == "Y" ]] && git show "$commit_id"
}

restore_file() {
    check_git_repo || return
    echo "${YELLOW}Recent commits:${RESET}"
    git log --oneline -10
    local commit_id file_path confirm
    read -r -p "Commit ID to restore from: " commit_id
    read -r -p "File path relative to project root: " file_path
    [[ -n "$commit_id" && -n "$file_path" ]] || return
    echo "${YELLOW}This changes the working copy of: $file_path${RESET}"
    read -r -p "Continue? (y/N): " confirm
    [[ "$confirm" == "y" || "$confirm" == "Y" ]] || return
    git restore --source="$commit_id" --worktree -- "$file_path"
    echo "${GREEN}[OK] File restored in the working directory. Review it before deploying.${RESET}"
}

show_github() {
    echo "Repository: ${GITHUB_URL}"
    echo "Open this URL in your local browser."
}

create_snapshot() {
    check_auth || return
    need_command tar || return
    local timestamp snapshot_name temp_dir
    timestamp="$(date '+%Y-%m-%d_%H-%M-%S')"
    snapshot_name="QuantAlgo_Snapshot_${timestamp}"
    echo "A new PRIVATE repository will be created:"
    echo "  ${GITHUB_USER}/${snapshot_name}"
    local confirm
    read -r -p "Continue? (y/N): " confirm
    [[ "$confirm" == "y" || "$confirm" == "Y" ]] || return

    if gh repo view "${GITHUB_USER}/${snapshot_name}" >/dev/null 2>&1; then
        echo "${RED}[ERROR] Snapshot repository already exists.${RESET}"
        return
    fi

    temp_dir="$(mktemp -d)"
    trap 'rm -rf "${temp_dir:-}"' RETURN

    echo "${YELLOW}Copying project files while excluding secrets and runtime folders...${RESET}"
    tar -C "$PROJECT_ROOT" \
        --exclude='./.git' \
        --exclude='./.env' --exclude='./.env.*' \
        --exclude='*/.env' --exclude='*/.env.*' \
        --exclude='*/node_modules' --exclude='./node_modules' \
        --exclude='./frontend/dist' --exclude='*/__pycache__' \
        --exclude='./.venv' --exclude='./venv' \
        --exclude='./backups' --exclude='./logs' \
        --exclude='*.log' --exclude='*.pyc' \
        --exclude='*.pem' --exclude='*.key' \
        -cf - . | tar -C "$temp_dir" -xf -

    (
        cd "$temp_dir"
        git init -b main
        git config user.name "QuantAlgo"
        git config user.email "quantalgo1010@gmail.com"
        git add -A
        check_sensitive_staged_files
        git commit -m "QuantAlgo snapshot ${timestamp}"
        gh repo create "${GITHUB_USER}/${snapshot_name}" --private \
            --description "QuantAlgo source snapshot ${timestamp}" \
            --source=. --remote=origin --push
    ) || {
        echo "${RED}[ERROR] Snapshot creation or push failed.${RESET}"
        return
    }

    echo "${GREEN}[OK] Private snapshot created:${RESET}"
    echo "https://github.com/${GITHUB_USER}/${snapshot_name}"
}

list_snapshots() {
    check_auth || return
    echo "${CYAN}=== Snapshot repositories under ${GITHUB_USER} ===${RESET}"
    gh repo list "$GITHUB_USER" --limit 100 \
        --json name,createdAt,isPrivate \
        --jq '.[] | select(.name | contains("QuantAlgo_Snapshot")) | "\(.name)  \(.createdAt)  private=\(.isPrivate)"'
    echo
    echo "All repositories: https://github.com/${GITHUB_USER}?tab=repositories"
}

main() {
    while true; do
        show_menu
        local choice
        read -r -p "Select option: " choice || exit 0
        case "$choice" in
            1) do_backup ;;
            2) view_all_backups ;;
            3) view_backup_changes ;;
            4) search_by_date ;;
            5) view_backup_details ;;
            6) restore_file ;;
            7) show_github ;;
            8) create_snapshot ;;
            9) list_snapshots ;;
            0) echo "Goodbye!"; exit 0 ;;
            *) echo "${RED}Invalid option. Try again.${RESET}" ;;
        esac
        pause_menu
    done
}

main "$@"

#!/bin/sh
# Из исходного репозитория: sh export-git-tree.sh ИТОГ файл.patch [НАЧАЛО]
set -eu
umask 077

if [ "$#" -lt 2 ] || [ "$#" -gt 3 ]; then
    echo "Использование: sh export-git-tree.sh ИТОГ файл.patch [НАЧАЛО]" >&2
    exit 2
fi

out_dir=$(cd "$(dirname "$2")" && pwd -P)
out="$out_dir/$(basename "$2")"
if [ -e "$out" ] || [ -L "$out" ]; then
    echo "Файл уже существует: $out" >&2
    exit 1
fi

revision=$(git rev-parse --verify "$1^{commit}")
tree=$(git rev-parse --verify "$revision^{tree}")
if [ "$#" -eq 3 ]; then
    base=$(git rev-parse --verify "$3^{commit}")
    base_tree=$(git rev-parse --verify "$base^{tree}")
fi
empty=$(git hash-object -t tree --stdin </dev/null)
format=$(git rev-parse --show-object-format)
work=$(mktemp -d "$out_dir/.tree-export.XXXXXXXX")
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM

{
    printf 'Source-Commit: %s\nSource-Tree: %s\n' "$revision" "$tree"
    if [ "$#" -eq 3 ]; then
        printf 'Base-Commit: %s\nBase-Tree: %s\n' "$base" "$base_tree"
        git -c core.quotePath=true ls-tree --full-tree -r -t "$base_tree" > "$work/base-tree"
        sed 's/^/# /' "$work/base-tree"
    fi
    printf '\n'
    git diff --binary --full-index --no-renames --no-textconv --no-ext-diff \
        --submodule=short --ignore-submodules=none \
        --no-color --no-relative --src-prefix=a/ --dst-prefix=b/ "$empty" "$tree" --
} > "$work/snapshot.patch"

# Временный репозиторий проверяет, что патч самодостаточен.
restored=$(
    unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE GIT_OBJECT_DIRECTORY \
        GIT_ALTERNATE_OBJECT_DIRECTORIES
    git init -q --bare --object-format="$format" "$work/check.git" || exit 1
    if [ "$tree" != "$empty" ]; then
        git --git-dir="$work/check.git" -c apply.ignoreWhitespace=no apply \
            --cached --whitespace=nowarn "$work/snapshot.patch" || exit 1
    fi
    git --git-dir="$work/check.git" write-tree
)
if [ "$restored" != "$tree" ]; then
    echo "Дерево после восстановления $restored отличается от исходного $tree" >&2
    exit 1
fi

ln "$work/snapshot.patch" "$out"
printf 'Сохранён %s\nКоммит %s\nДерево %s\n' "$out" "$revision" "$tree"

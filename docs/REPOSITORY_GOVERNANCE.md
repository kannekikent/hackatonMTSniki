# Командные права и защита main

Владелец `kannekikent` только координирует и принимает результаты. A — `lit-kostyan`, B — `flidwsws`, C — `ezz`; все используют Codex. Разработчикам достаточно Write, административные права не требуются. При подготовке INIT-02 A и B имели Write, C получил приглашение Write; перед стартом проверить его принятие. CODEOWNERS для приглашённого участника может не работать до принятия приглашения.

## Проверки PR
`scripts/check_pr_role.py` сверяет фактического автора PR (`github.event.pull_request.user.login`) с ролью префикса: `a/`, `b/`, `c/`, `coord/`. Особая историческая ветка `chore/INIT-01-bootstrap` разрешена только координатору. `scripts/check_scope.py` затем проверяет изменённые пути, включая удаления и переносы. Данные события передаются только через env и кавычки; `pull_request_target` не используется, токены и секреты PR не нужны.

CODEOWNERS отвечает за владельцев и запросы review, а не разграничивает Git-права. Проверки workflow также должны проходить независимое review: автор PR может предложить изменения самого workflow, и префикс/CI не заменяет защиту main и человеческую проверку. Изменения CI, scripts и CODEOWNERS разрешены только координационным PR.

## Действия после merge INIT-02
INIT-02 нельзя объединять автоматически. Другой участник с Write проверяет PR и одобряет его; затем PR может объединить участник с Write. После merge координатор включает защиту main. До фактического применения и повторной проверки через API защита считается отсутствующей.

Ручная настройка, если API недоступен: Settings → Branches → Add classic branch protection rule, шаблон `main`:
1. Require a pull request before merging, Require approvals: 1; Dismiss stale pull request approvals when new commits are pushed.
2. Require review from Code Owners: выключено. Единственный владелец модуля может быть автором PR; одобряет другой участник.
3. Require status checks to pass before merging: выбрать фактически существующий check-run `contracts-and-scope` от GitHub Actions (имя подтверждено API на INIT-01). Не подменять его названием workflow `Starter checks`.
4. Require conversation resolution before merging: включено.
5. Do not allow bypassing the above settings / Include administrators: включено; не добавлять исключений для обычного обхода.
6. Allow force pushes и Allow deletions: выключено. Не ограничивать разрешённые push пользователями так, чтобы разработчики с Write не могли объединять PR после независимого review.
7. Сохранить и повторно проверить правило для main. Видимость репозитория остаётся публичной.

Эквивалентные поля REST API `PUT /repos/kannekikent/hackatonMTSniki/branches/main/protection` после merge: `required_status_checks.strict=true`, context `contracts-and-scope`; `enforce_admins=true`; `required_pull_request_reviews.dismiss_stale_reviews=true`, `require_code_owner_reviews=false`, `required_approving_review_count=1`; `restrictions=null`; `required_conversation_resolution=true`; `allow_force_pushes=false`; `allow_deletions=false`. Не добавлять bypass grants. После применения подтвердить значения GET-запросом; в INIT-02 до merge этот PUT не выполняется.

Milestone первого этапа — `Foundation — Days 1–2`, без due date до подтверждения даты дня 1. Первые Issues A01/B01/C01 назначаются соответствующим разработчикам; свои рабочие ветки они создают сами. Фактические остатки лимитов участники сообщают сами; 70% — только начальная оценка.

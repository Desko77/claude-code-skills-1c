---
name: ai-edt-tools
description: "EDT-based 1C:Enterprise (1С:Предприятие 8.3+) development via the EDT MCP server - BSL code analysis and editing, metadata inspection and construction, module navigation, query validation, managed forms, error checking, debugging, infobase update. Use when the project is an EDT workspace: 1C/BSL modules, .mdo metadata, 1C queries, managed forms. Not for 1C 7.7 (.1s/.ert/1Cv7.MD) and not for Configurator-format sources without an EDT project - those have their own skills."
---

# AI-EDT MCP Tools

[AI-EDT](https://github.com/Desko77/ai-edt) работает внутри запущенной 1C:EDT ([update site](https://desko77.github.io/ai-edt/)). Ссылки, определения, иерархия вызовов и структура модуля читаются из BM-модели и AST; для поиска по тексту и регулярным выражениям есть `code_search operation=text_search`. В `references/` выбирайте справочник нужного инструмента или фасада.

> Каталог относится только к AI-EDT. Для другого MCP-плагина сверяйте ключ сервера, имена инструментов и операции с `tools/list` и его документацией. Проверки после правок и запрет ручных правок файлов EDT действуют и там.

## Vanessa: контракт владения клиентом

При `Pending` опрашивайте прежний `runKey`. Если `cleanupRequired=true`, только `retryable=true` разрешает повтор очистки по тому же ключу. При `retryable=false` разберите сбой освобождения hold/claim. Без `retryable` проверьте состояние ключа и ресурсов; не повторяйте мутацию или запуск.

`containmentProof` в `Pending` и при незавершенной очистке хранит наблюдение, а не текущую проверку живости; в итоговом ответе его может не быть. `notYetProven` не подтверждает выход процессов. `jobObjectActiveProcessesZero` подтверждает выход корня и нулевой счет Job Object; `rootHandleExit` относится к корню вне Job Object. На проверенной конфигурации Windows TestClient входил в Job Object Vanessa, после отмены счет был нулевым; отдельный TestClient сохранялся при завершении и отмене. См. `references/infobase-debug-tests.md`.

## When to Use

- Анализ и правка BSL: модули, методы, ссылки, вызовы, рефакторинг.
- Метаданные: чтение, создание, изменение, удаление, переименование с каскадом.
- Управляемые формы: структура, скриншот из WYSIWYG-редактора, правка без ручного XML.
- Обычные формы EDT (`Form.oform`): `ordinary_forms` для раскладки, импорта и `inspect_layout`; модуль -
  стандартным инструментам, аргументы - `references/ordinary-forms.md`. Вкладки "Форма"/"Модуль" (BSL),
  `Ctrl+S`; при конфликте черновик остается (1.3.0).
- Запросы 1С: валидация синтаксиса и семантики до запуска.
- Ошибки проекта, обновление ИБ, юнит-тесты YAxUnit, отладка и профилирование.

Для BSL и метаданных 1С этот сервер приоритетнее Grep/Read и точнее любого текстового поиска.

## Когда НЕ использовать

- **1С 7.7** (`.1s`, `.ert`, `1Cv7.MD`) - скил `1c77-dev` и сервер `1c77-metadata`: инструменты EDT к 7.7
  неприменимы.
- **Проект в формате Конфигуратора без EDT-проекта** - для XML-выгрузки есть отдельные
  скилы `1c-*` (cf/epf/erf). Обычные формы EDT обслуживает `ordinary_forms`.
- **Данные живой базы вне отладочной сессии** - скил `1c-mcp-toolkit` по HTTP.
- **EDT не запущена** - инструменты недоступны; сообщить пользователю, а не переходить на ручную правку
  файлов проекта.

## Prerequisites

`get_edt_version` - проба. Не ответил - корректный вывод "ai-edt недоступен", а НЕ "EDT не запущена": та же
картина бывает при недоступном MCP-сервере, зависшей очереди вызовов и несовместимом плагине. При ошибке
связи или timeout `self_status` НЕ вызывать - он на том же сервере; он полезен только когда сервер отвечает,
но операция не проходит. Разбор случаев и что делать в каждом - `rules/mcp-tool-priority.md`, раздел "Когда
инструменты недоступны". Коротко: анализировать без MCP можно, писать в проект вслепую - нельзя.

## Встроенное руководство маршрутов

`initialize` и `server/discover` передают `instructions` со ссылкой `aiedt://guidance`.
Перед выбором запуска, импорта, экспорта или маршрута обычной формы прочитайте ресурс через
MCP `resources/read` с `uri=aiedt://guidance`. Он отражает доступность реестра и пресета на момент
чтения, а не гарантирует следующий вызов. Скрытый, но вызываемый alias не равен выключенному
инструменту; именованный отказ обходить нельзя. Отказ одного аргумента не означает недоступность EDT.

## Ключевые фасады - точки входа

Фасад заменяет набор родственных standalone-инструментов: одна точка входа, действие выбирается параметром
`operation` (у отладчика - `action`). У большинства есть встроенная справка: `operation=help`, детали
конкретной операции - `operation=help topic=<операция>`. `find=<слова>` ищет по справке фасада и
называет тему, по которой открыть раздел целиком.

| Фасад | Когда брать |
|---|---|
| `code_search` | исследовать код и модель: поиск, ссылки, определения, иерархия вызовов, символы. Только чтение |
| `edit_metadata` | создавать и менять метаданные и формы; массовые правки - `batch=true` |
| `diagnostics` | ошибки проекта, сводки, перевалидация, проверка перед экспортом |
| `launch_debugger` | отладка целиком: запуск и attach, точки останова, шаги, переменные, evaluate, профилирование |
| `project_admin` | проекты, конфигурации, подсистемы, resync на диск, перезапуск EDT |
| `infobase_admin` | ИБ и запуск: приложения, базы из списка EDT, создание и удаление ИБ, учетные данные, обновление, выгрузка и загрузка всей базы как `.dt`, `sync_control` |
| `config_io` | импорт и экспорт конфигурации и отдельных артефактов, включая конфигурацию и расширение из самой базы |
| `insights` | метрики, графы зависимостей, сравнение конфигураций, анализ влияния |
| `security_audit` | роли, RLS, чувствительные данные |
| `docs_lookup` | документация платформы и встроенная справка объектов |
| `workspace_marks` | теги, объекты по тегам, закладки, задачи |
| `cluster_admin` | читать и изменять иерархию кластеров навигатора: коллекции, вложенные папки, размещение объектов |
| `tag_admin` | создание, изменение, удаление, назначение и снятие меток; `dryRun` и доступ под пресетами - раздел `tag_admin` в `references/facades-workspace-and-git.md` |
| `git` | репозиторий проекта внутри EDT: статус, ветки, история, коммит названных файлов, переход по веткам, изменения файла и его возврат из коммита, точка восстановления перед объединением и ее удаление (записи гасятся как `git_commit` / `git_checkout` / `git_revert_file` / `git_create_merge_restore_point` / `git_delete_merge_restore_point`) |
| `yaxunit_tests` | юнит-тесты YAxUnit; `installYaxunit=true` устанавливает движок и подтверждает оба флага безопасности снятыми, если не `yaxunitUnsafeMode=false` |

**Данных информационной базы у плагина нет.** `browse_data`, `execute_query` и фасад `data_access` из него
удалены - звать их бесполезно. Запрос или чтение данных живой базы - скил `1c-mcp-toolkit` (обработка по HTTP). Отладка отдает только состояние исполнения текущего кадра
(`get_variables`, `evaluate_expression`), а не таблицы базы.

**Единственное исключение - журнал регистрации файловой базы** (с 0.2.27): `infobase_admin operation=read_event_log`
читает журнал файлами рядом с базой, без платформы; серверная база и `1Cv8.lgd` отвечают именованным отказом.
Отборы - раздел `infobase_admin` в `references/facades-infobase-health-and-reference.md`. Это не запрос к данным.

Для бэкапа CF/CFE сверьте проект, ИБ, цель и путь. Не запускайте обновление. Примите только успешный итог
и свежий непустой файл этого запуска. Условия сверки - `edt-thick-client-monopoly`.

**Конфигурация и изменения самой базы** (0.2.56): `config_io` `export_database_configuration` / `export_database_extension`
выгружают конфигурацию или расширение, канонический
`infobase_admin operation=sync_control syncOperation=retrieve_database_changes` подтягивает изменения в
проект (standalone `sync_control operation=...` скрыт под Canonical; `replaceLocal=true` заменяет
локальные правки), `export_database_snapshot` / `restore_database_snapshot` - вся база одним `.dt`.
Доводы - `references/facades-workspace-and-git.md`, `references/facades-infobase-health-and-reference.md`.

**Напарник 1.0.7, 1.0.8 и 1.1.0** (1.1.0 - с 1.3.1): мост `naparnik` принимает все три версии;
`operation=status` отвечает `supportedVersion: "1.0.7, 1.0.8, 1.1.0"`.

Состав операций каждого фасада - файлы `references/facades-*.md`, здесь только маршрут: перечни операций намеренно
не дублируются, иначе два списка расходятся.

Не фасады, вызываются напрямую: `vanessa` (сценарии Vanessa Automation, снимок формы работающей 1С -
доводы в каталоге инструментов), `self_status`, конструкторы `dcs_workshop` (СКД),
`mxl_workshop` (табличные документы), `xdto_workshop` (XDTO-пакеты), `extension_workshop` (расширения и
заимствование), `external_object_workshop` (внешние обработки и отчеты), `external_data_source_workshop`.

Для `.feature` с профилями Vanessa передайте `launchConfigurationName` (явный пользователь,
допустим пустой пароль) и `testClientProfile` (у каждого пользователя 1С свои). В `.feature`
обязателен литерал `$$TestClientProfile$$`; шаг `И я закрываю TestClient "$$TestClientProfile$$"` -
рекомендация, не условие допуска плагина. Нет профиля - отказ. При `infobaseRestored=false`
и `retryable=false` восстановите ИБ в EDT, не повторяйте.

Часть standalone-инструментов поглощена фасадами и остается backward-compat алиасами (примеры):
`get_project_errors` / `clean_project` / `revalidate_objects` -> `diagnostics`; `debug_launch` /
`set_breakpoint` / `step` / `resume` -> `launch_debugger`; `get_tags` / `get_objects_by_tags` /
`get_bookmarks` / `get_tasks` -> `workspace_marks`.

**Под пресетом Canonical поглощенные имена скрыты из `tools/list`** (оставаясь вызываемыми), поэтому
канонический вызов - через фасад: `diagnostics operation=get_project_errors`, `launch_debugger action=launch`.
Ниже и в references имена операций пишутся короткой формой для узнаваемости.

Поглощены НЕ все. Самостоятельными остаются, в частности, `write_module_source`, `validate_query`,
`validate_module_queries`, `remove_method`, `get_edt_version`, `read_module_source`, `read_method_source`,
`get_module_structure`, `list_modules`, `ai_context`, `diff_module`, `get_form_structure`,
`get_form_screenshot`, `code_review`. Список не исчерпывающий - сверяться с `tools/list` и
`references/facades-code-debug-diagnostics.md`. Записи BSL в `code_search` нет вовсе: он только читает.

## Навигация по references

| Нужно | Файл |
|---|---|
| Рабочее пространство, Git, метки, кластеры, импорт и экспорт, статусы задач MCP, вызов через фасад | `references/facades-workspace-and-git.md` |
| Информационная база, `/health`, YAxUnit, документация платформы | `references/facades-infobase-health-and-reference.md` |
| Поиск кода, отладка, диагностика, графы, аудит, Напарник | `references/facades-code-debug-diagnostics.md` |
| Метаданные и схема компоновки данных | `references/facades-metadata-and-dcs.md` |
| Макеты, расширения, XDTO, внешние отчеты и обработки, источники данных, поддержка | `references/facades-artifacts-and-support.md` |
| Чтение и запись BSL: допустимые пути, `unchanged`, поиск неиспользуемых методов | `references/code-and-model.md` |
| Создание и правка метаданных, формы, макеты, конструкторы | `references/metadata-forms-constructors.md` |
| Обычные формы EDT, контейнер Form.oform, раскладка, модуль и импорт | `references/ordinary-forms.md` |
| ИБ, запуск и отладка, deadline и сверка имен YAxUnit, отсутствующий `featurePath` Vanessa | `references/infobase-debug-tests.md` |
| Ошибки проекта, валидация, метрики, графы, безопасность | `references/diagnostics-analysis-security.md` |
| Проект и воркспейс, метки, задачи, композитные агентские инструменты, пресеты видимости | `references/project-tags-agent-helpers.md` |
| Готовый порядок вызовов под конкретную задачу | `references/workflows.md` |
| Теги ошибок, троттлинг, грабли, большие конфигурации, sync_control | `references/gotchas-and-errors.md` |

Каталог в `references/` - снимок `docs/tools/README.ru.md` AI-EDT 1.4.0 (156 имен, под Canonical 53; шапка -
общий блок); отстает от рабочего дерева.

Инструмент не нашелся в каталоге - не считать, что его нет, и не уходить в ручной обход. Порядок поиска:
`tools/list` текущей сессии (там актуальный набор с учетом пресета) -> `operation=help` у профильного фасада
(каталог операций) -> `edit_metadata operation=help topic=availability` (что доступно на этом runtime).
`self_status` для этого НЕ годится: он показывает состояние сервера, служб EDT и очереди, а не каталог
инструментов. Каталог устарел - пересобрать снимок из docs проекта, а не дописывать по памяти: именно так в
скил попадали инструменты из старых версий.

## Критические запреты и проверки

Полный список обязательных проверок с лимитами - `rules/mcp-tool-priority.md`, раздел "Обязательные
проверки" (единственный источник). Здесь только то, без чего скил применять нельзя.

1. **BSL пишется через `write_module_source`**, а не Edit/Write по `.bsl` (режимы - `rules/edt-bsl-write-safety.md`).
   Метод удаляет `remove_method` (1.3.0): `mode=preview` дает спан и `token`, `mode=apply` с ним пишет;
   удаление >50% строк модуля длиннее 10 требует `confirmFullReplace=true` после проверки предпросмотра.
2. **Формы правятся form-операциями `edit_metadata`**, а не ручным XML в `.form`.
3. **`validate_query` после каждого запроса**; для СКД - `dcsMode=true`. Все запросы модуля проверяет
   `validate_module_queries` (1.3.0): `valid` / `invalid` / `notChecked` с причиной; пустой скан - не успех.
4. **`validate_for_export` перед записью в ИБ и сборкой артефактов**, включая неявную запись у
   `yaxunit_tests`. `bypassedCheckIds` пропускает все находки указанных типов проверок (убедитесь, что
   среди них нет находок задачи); пропущенное - в `bypassedFindings`/`bypassedCount`, `skipValidation=true`
   отключает всю проверку без отчета (`mcp-tool-priority.md`).

Остальные обязательные проверки (`ask_1c_ai` с обязательной верификацией его замечаний, порядок
`revalidate_objects` -> `get_project_errors`, лимиты итераций, поведение при отказе сервера) не
перечисляются здесь во избежание расхождений - они в `rules/mcp-tool-priority.md`, раздел "Обязательные
проверки", пункты 1-6.

## Экономия контекста

- `ai_context` с `target=<FQN>` и `depth=standard` - один вызов вместо metadata + modules + structure.
  Замер размеров ответов и предел `maxMethods` - `references/code-and-model.md`, раздел `ai_context`.
- `get_module_structure` -> `read_method_source` вместо чтения модуля целиком: работает и на модулях 25k+
  строк, отдает точные границы методов дешево по токенам. В AI-EDT 1.1 для чтения нескольких методов из одного снимка используйте `methodBatch`: JSON-массив из от 1 до 25 имен вместо `methodName`.
- Крупные карты (`list_modules`, каталог FQN, структура большого модуля) кэшировать один раз в
  gitignored-файл проекта, а не перезапрашивать.
- Тяжелые выборки уводить в субагента, чтобы сырье не оседало в основном контексте. Детали и запреты -
  `references/gotchas-and-errors.md`.

## Инструменты по требованию (DSH)

В DSH инструмент AI-EDT загружается через `<сервер>__load_tools`; `unknown tool "..."` - не загружен (`mcp-tool-priority.md`).

## Обработка ошибок

Не ретраить вслепую: сигналы `Pending`/`runKey`, `propertyMismatch`, `requiresCascadeForms`,
`*ApiNotFound`, `BSL model is not available` требуют разных действий. Полная таблица - 
`references/gotchas-and-errors.md`. Лимиты повторов и правило остановки (сменить подход, а не бросить
задачу) заданы в `rules/mcp-tool-priority.md`, раздел "Троттлинг и ошибки" - там единственный источник.

**Имя аргумента проверяется так же, как имя инструмента** (1.4.0): неизвестный аргумент - отказ пишущего
или предупреждение с `ignoredArguments` у читающего; `uiBusy` - запись не началась, сначала
`diagnostics operation=model_availability` (`mcp-tool-priority.md`, `references/diagnostics-analysis-security.md`).

Подтвержденный дефект плагина или пожелание к нему - issue в `Desko77/ai-edt` через скил `report-issue`:
воспроизведение, поиск дубликата, обезличенный черновик, отправка только с согласия пользователя. Не дефект
плагина: EDT не запущена или проект не загружен, `*ApiNotFound` и `dcsFactoryMethodNotFound` (в запущенной
EDT нет нужного API), ошибка в конфигурации или в самом вызове. Дефект платформы 1С, другого плагина EDT
или MCP-клиента - назвать продукт и куда он принимает сообщения; вопрос без дефекта - тема Telegram
`https://t.me/AI_EDT_1c/23`.

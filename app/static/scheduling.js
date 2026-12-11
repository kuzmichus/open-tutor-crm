/**
 * OpenTutorCRM — состояние страниц «Составление расписания» (Alpine.js).
 *
 * Здесь только клиентское состояние: поле выбора ученика приклеено к
 * мгновенному POST добавления в черновик. Само поле — общий виджет
 * `createPersonPicker` (`picker.js`): список открывается сразу по клику,
 * фильтруется по вводу, выглядит как в форме ученика и группы.
 *
 * Добавление мгновенное: выбор в списке сразу отправляет POST, ответ —
 * готовый партиал списка (`#draft-members`), htmx подменяет контейнер.
 * Кнопки «Сохранить» и накопления в форме нет — так гонка вкладок и
 * устаревший список пикера дают понятную ошибку сервера, а не дубль.
 *
 * Интервалы и двухшаговое подтверждение удаления — обычные формы и inline
 * `x-data`, отдельного JS им не нужно.
 *
 * Каталог окон (TOCRM-79) держит выбор флажков и позиции ползунков. Без
 * скриптов форма отправляет значения по умолчанию из разметки, поэтому
 * вся логика ниже — удобство, а не условие работы.
 *
 * Подключается только на страницах модуля и строго до `alpine.min.js`:
 * подписка на `alpine:init` должна сработать раньше обхода DOM.
 */
(function () {
  "use strict";

  /* Подписи дней недели повторяют `WEEKDAY_LABELS` сервера: строка
     каталога подписана временем занятия, и после движения ползунка её
     нужно переписать на клиенте. */
  var WEEKDAYS = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];

  /* Красная зона у соседа: 15 минут — та же величина, что в
     `window_catalog.RED_ZONE_MIN`. Значение нужно, чтобы решить, когда
     предупреждение о близости ещё показывать. */
  var RED_ZONE_MIN = 15;

  function minutesLabel(minutes) {
    var hours = Math.floor(minutes / 60);
    var rest = minutes % 60;
    return (hours < 10 ? "0" : "") + hours + ":" + (rest < 10 ? "0" : "") + rest;
  }

  function intAttr(row, name, fallback) {
    var value = parseInt(row.getAttribute(name), 10);
    return isNaN(value) ? fallback : value;
  }

  document.addEventListener("alpine:init", function () {
    /* Поле «Добавить ученика» в карточке черновика. `draftId` — из
       шаблона, чтобы адрес POST не собирался в JS из DOM. */
    Alpine.data("schedulingPicker", function (draftId) {
      return window.mergePersonPicker(
        window.createPersonPicker({
          searchFields: ["name", "grade"],
          choose: function (item) {
            this.addToDraft(item);
          },
        }),
        {
          draftId: draftId || "",

          init: function () {
            this.initPicker(this.$root);
          },

          addToDraft: function (item) {
            if (!item || !this.draftId) return;
            var url = "/tutor/schedules/" + this.draftId + "/members";
            window.htmx.ajax("POST", url, {
              source: this.$root,
              target: "#draft-members",
              swap: "innerHTML",
              values: { student_id: item.id },
            });
          },
        }
      );
    });

    /* Каталог окон волны. `limit` — занятий в неделю, `canCreateBase` —
       разрешено ли создание в этом состоянии: при неполном каталоге
       флажки заблокированы, потому что набор недели не набрать (D10).
       Ключ строки — `weekday:window_start`, а не позиция занятия: одна
       строка — одно окно дня, и её состояние не зависит от ползунка. */
    Alpine.data("windowCatalog", function (limit, canCreateBase) {
      return {
        limit: limit || 0,
        canCreateBase: canCreateBase === true,
        selected: {},
        positions: {},

        rowKey: function (row) {
          return (
            row.getAttribute("data-weekday") +
            ":" +
            row.getAttribute("data-window-start")
          );
        },

        /* Позиция занятия по умолчанию — первая на сетке; её же содержит
           `value` флажка в разметке, поэтому без скриптов POST получает
           ровно то, что видно. */
        position: function (row) {
          var key = this.rowKey(row);
          if (Object.prototype.hasOwnProperty.call(this.positions, key)) {
            return this.positions[key];
          }
          return intAttr(row, "data-first", 0);
        },

        slotValue: function (row) {
          return row.getAttribute("data-weekday") + ":" + this.position(row);
        },

        slotLabel: function (row) {
          var weekday = intAttr(row, "data-weekday", 0);
          var duration = intAttr(row, "data-duration", 0);
          var start = this.position(row);
          return (
            (WEEKDAYS[weekday] || "") +
            ", " +
            minutesLabel(start) +
            "–" +
            minutesLabel(start + duration)
          );
        },

        isChecked: function (row) {
          return this.selected[this.rowKey(row)] === true;
        },

        weekdayTaken: function (weekday) {
          var prefix = weekday + ":";
          return Object.keys(this.selected).some(function (key) {
            return key.indexOf(prefix) === 0;
          });
        },

        /* Флажок заблокирован, если создание недоступно вовсе, если
           набран лимит недели или если в этом дне уже отмечено другое
           окно: в день недели выбирается одна позиция занятия. */
        isDisabled: function (row) {
          if (!this.canCreateBase) return true;
          var key = this.rowKey(row);
          if (this.selected[key]) return false;
          if (Object.keys(this.selected).length >= this.limit) return true;
          return this.weekdayTaken(row.getAttribute("data-weekday"));
        },

        toggle: function (row, checked) {
          var key = this.rowKey(row);
          var next = Object.assign({}, this.selected);
          if (checked) {
            next[key] = true;
          } else {
            delete next[key];
          }
          this.selected = next;
        },

        /* Движение ползунка отмечает окно: двигать занятие в невыбранном
           окне бессмысленно, а снимать флаг отдельным кликом — лишний
           шаг. Значение флажка переписывается через `slotValue`. */
        move: function (row, value) {
          var minutes = parseInt(value, 10);
          if (isNaN(minutes)) return;
          var first = intAttr(row, "data-first", minutes);
          var last = intAttr(row, "data-last", minutes);
          if (minutes < first) minutes = first;
          if (minutes > last) minutes = last;
          var key = this.rowKey(row);
          var positions = Object.assign({}, this.positions);
          positions[key] = minutes;
          this.positions = positions;
          if (!this.selected[key]) {
            var selected = Object.assign({}, this.selected);
            selected[key] = true;
            this.selected = selected;
          }
        },

        /* Предупреждение о близости соседа считается от позиции, а не от
           строки: внутри красной зоны показывается фактический промежуток,
           а за её пределами предупреждения нет. Позиция при этом остаётся
           допустимой — близость не блокирует создание. */
        neighborMessage: function (row) {
          var form = row.closest(".schedule-catalog");
          var distanceTemplate =
            (form && form.getAttribute("data-neighbor-distance")) ||
            "До соседнего занятия {minutes} мин";
          var touchLabel =
            (form && form.getAttribute("data-neighbor-touch")) ||
            "Занятие вплотную к соседнему";

          var start = this.position(row);
          var duration = intAttr(row, "data-duration", 0);
          var windowStart = intAttr(row, "data-window-start", start);
          var windowEnd = intAttr(row, "data-window-end", start + duration);
          var lead = intAttr(row, "data-red-lead", 0);
          var tail = intAttr(row, "data-red-tail", 0);

          var gaps = [];
          if (lead > 0 && start - windowStart < RED_ZONE_MIN) {
            gaps.push(start - windowStart);
          }
          if (
            tail > 0 &&
            windowEnd - (start + duration) < RED_ZONE_MIN
          ) {
            gaps.push(windowEnd - (start + duration));
          }
          if (!gaps.length) return "";
          var closest = Math.min.apply(null, gaps);
          if (closest <= 0) return touchLabel;
          return distanceTemplate.replace("{minutes}", String(closest));
        },

        canCreate: function () {
          return (
            this.canCreateBase &&
            this.limit > 0 &&
            Object.keys(this.selected).length === this.limit
          );
        },
      };
    });
  });
})();

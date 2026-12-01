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
 * Подключается только на страницах модуля и строго до `alpine.min.js`:
 * подписка на `alpine:init` должна сработать раньше обхода DOM.
 */
(function () {
  "use strict";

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
  });
})();

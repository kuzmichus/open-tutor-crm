/**
 * OpenTutorCRM — клиентское состояние заявок и форм (Alpine.js).
 *
 * Здесь только закрытие модалок и копирование ссылки/iframe в буфер.
 * Список, карточка и диалог формы приходят готовым HTML с сервера;
 * бизнес-проверки и валидация остаются на сервере.
 *
 * Подключается только на странице заявок и строго до `alpine.min.js`:
 * подписка на `alpine:init` должна сработать раньше обхода DOM.
 */
(function () {
  "use strict";

  document.addEventListener("alpine:init", function () {
    /* Карточка заявки: приходит свопом в #modal и закрывается крестиком,
       оверлеем или Escape. Проверка `isConnected` не даёт уже удалённому
       узлу закрыть только что открытую следующую карточку. */
    Alpine.data("leadCard", function () {
      return {
        open: true,

        close: function () {
          if (!this.$root.isConnected) return;
          this.open = false;
          var modal = document.getElementById("modal");
          if (modal) modal.innerHTML = "";
        },
      };
    });

    /* Диалог формы: создание возвращает редактирование с id и ссылкой,
       поэтому закрывается отдельным событием `lead-form-closed`, а не
       общим `lead-saved` (оно обновляет список форм и остаётся в диалоге). */
    Alpine.data("leadFormDialog", function () {
      return {
        open: true,

        close: function () {
          if (!this.$root.isConnected) return;
          this.open = false;
          var modal = document.getElementById("modal");
          if (modal) modal.innerHTML = "";
        },
      };
    });

    /* Копирование ссылки/HTML-кода в буфер. Текст приходит из data-copy,
       которую заполнил сервер; в браузере нет ни одной строки адреса.
       В браузере без Clipboard API показываем ошибку копирования —
       сама ссылка и код видны в разметке. */
    Alpine.data("leadCopy", function () {
      return {
        copied: "",
        copyFailed: false,

        copy: function (text, key) {
          var self = this;
          var mark = key || "1";
          function done() {
            self.copied = mark;
            self.copyFailed = false;
          }
          function failed() {
            self.copyFailed = true;
          }
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text || "").then(done, failed);
          } else {
            failed();
          }
        },
      };
    });
  });
})();

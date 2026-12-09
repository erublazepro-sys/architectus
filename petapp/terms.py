


TERMS_TEXT = {'ru': ('УСЛОВИЯ ИСПОЛЬЗОВАНИЯ И ОТКАЗ ОТ ОТВЕТСТВЕННОСТИ',
        'Закрыть',
        [('1. Программа предоставляется «как есть»',
          'Architectus («Программа») — свободное программное обеспечение, распространяемое по лицензии GNU GPL '
          'версии 3 (или более поздней). Программа предоставляется «как есть», БЕЗ КАКИХ-ЛИБО ГАРАНТИЙ, явных '
          'или подразумеваемых, включая гарантии товарной пригодности, пригодности для конкретной цели, '
          'бесперебойной работы и отсутствия ошибок. Вы используете Программу на свой риск.'),
         ('2. Микрофон, звук компьютера, клавиатура, экран и буфер обмена',
          'Программа может использовать микрофон и звук системы (режим прозрачности), следить за набором текста '
          'для исправления раскладки, делать снимки экрана и временно пользоваться буфером обмена. Слежение за '
          'набором (layout_fix) и за выделенным текстом (selection_fix) включены по умолчанию и работают в '
          'любом окне; набранное нигде не сохраняется и никуда не отправляется, оно остаётся только в памяти, '
          'пока вы печатаете строку. Чтобы прочитать выделенный текст, Программа на мгновение нажимает Ctrl+C и '
          'возвращает прежнее содержимое буфера обмена. Эти функции можно выключить в файле pet_config.json '
          '(layout_fix = false, selection_fix = false). Также Программа следит за папкой «Загрузки», чтобы '
          'сообщить о завершённой загрузке (download_watch = false выключает это). Звук в режиме прозрачности '
          'распознаётся на вашем компьютере (модель Whisper, лицензия MIT) и в интернет не отправляется. Снимок '
          'экрана делается только тогда, когда вы сами выделяете область. Вы сами отвечаете за то, чтобы '
          'использование этих функций соответствовало закону, включая законы о тайне переписки и разговоров, о '
          'записи и прослушивании и о защите персональных данных. Не включайте режим прозрачности, если не '
          'получили согласия всех участников разговора, где это требуется.'),
         ('3. Сторонние сервисы, библиотеки и передача данных',
          'Программа использует сторонние библиотеки с открытым исходным кодом (их список и лицензии — в файле '
          'THIRD_PARTY_NOTICES.txt и в окне «О программе / Лицензия») и может обращаться к сторонним '
          'онлайн-сервисам. Wikipedia: слова и названия, выделенные из распознанной речи в режиме прозрачности, '
          'отправляются туда как текстовый поисковый запрос (звук не отправляется); текст Википедии '
          'распространяется по лицензии CC BY-SA 4.0. MET Norway: для погоды отправляются координаты выбранного '
          'вами города и, как при любом запросе в интернет, ваш IP-адрес (данные — CC BY 4.0, «Based on data '
          'from MET Norway»). Telegram Bot API: только с вашим личным токеном бота; туда отправляются стикеры, '
          'которые вы создаёте. Токен хранится в файле pet_config.json открытым текстом, поэтому не передавайте '
          'этот файл другим людям. Эти сервисы принадлежат их владельцам, действуют по своим условиям и '
          'политикам конфиденциальности, могут измениться или перестать работать; вы сами отвечаете за '
          'соблюдение их условий. Режим переводчика и распознавание музыки в этой сборке недоступны. Автор не '
          'связан со сторонними сервисами и не отвечает за них.'),
         ('4. Лицензия, исходный код, графика',
          'Исходный код Программы открыт и доступен в репозитории проекта; полный текст GPL v3 — в файле '
          'LICENSE. Оплата за скомпилированную сборку — это оплата за упаковку, сборку и поддержку, а не за '
          'права на исходный код: вы вправе получить, изменять и распространять код на условиях GPL v3. Спрайты '
          '(картинки персонажа) получены рендером анимаций, созданных с помощью Adobe Mixamo; исходные 3D-файлы '
          '(FBX) в репозиторий и в сборку не входят. Mixamo и Adobe — товарные знаки Adobe Inc.; автор с ними '
          'не связан. Названия и товарные знаки других компаний принадлежат их владельцам.'),
         ('5. Показания системы',
          'Температура процессора и видеокарты, предупреждения о перегреве и другие показания приблизительны и '
          'не заменяют специализированные программы и диагностику. Автор не отвечает за повреждение '
          'оборудования и потерю данных.'),
         ('6. Ограничение ответственности',
          'В максимальной степени, разрешённой применимым законом, автор не несёт ответственности за любые '
          'прямые и косвенные убытки, упущенную выгоду, потерю данных и вред, возникшие из-за использования или '
          'невозможности использования Программы, даже если он был предупреждён о возможности таких '
          'последствий. Ничто в этих условиях не ограничивает ответственность там, где закон не допускает её '
          'ограничения.'),
         ('7. Принятие условий',
          'Установив или запустив Программу, вы подтверждаете, что прочитали эти условия и согласны с ними. '
          'Если не согласны — не используйте Программу.')]),
  'uk': ('УМОВИ ВИКОРИСТАННЯ ТА ВІДМОВА ВІД ВІДПОВІДАЛЬНОСТІ',
        'Закрити',
        [('1. Програма надається «як є»',
          'Architectus («Програма») — вільне програмне забезпечення, що поширюється за ліцензією GNU GPL версії '
          '3 (або пізнішої). Програма надається «як є», БЕЗ ЖОДНИХ ГАРАНТІЙ, явних чи неявних, зокрема гарантій '
          'товарної придатності, придатності для конкретної мети, безперебійної роботи та відсутності помилок. '
          'Ви використовуєте Програму на власний ризик.'),
         ('2. Мікрофон, звук комп’ютера, клавіатура, екран і буфер обміну',
          'Програма може використовувати мікрофон і звук системи (режим прозорості), стежити за набором тексту, '
          'щоб виправляти розкладку, робити знімки екрана та тимчасово користуватися буфером обміну. Стеження '
          'за набором (layout_fix) і за виділеним текстом (selection_fix) увімкнені за замовчуванням і працюють '
          'у будь-якому вікні; набране ніде не зберігається і нікуди не надсилається, воно лишається лише в '
          'пам’яті, поки ви друкуєте рядок. Щоб прочитати виділений текст, Програма на мить натискає Ctrl+C і '
          'повертає попередній вміст буфера обміну. Ці функції можна вимкнути у файлі pet_config.json '
          '(layout_fix = false, selection_fix = false). Також Програма стежить за текою «Завантаження», щоб '
          'повідомити про завершене завантаження (download_watch = false вимикає це). Звук у режимі прозорості '
          'розпізнається на вашому комп’ютері (модель Whisper, ліцензія MIT) і в інтернет не надсилається. '
          'Знімок екрана робиться лише тоді, коли ви самі виділяєте область. Ви самі відповідаєте за те, щоб '
          'використання цих функцій відповідало закону, зокрема законам про таємницю листування та розмов, про '
          'запис і прослуховування та про захист персональних даних. Не вмикайте режим прозорості, якщо не '
          'отримали згоди всіх учасників розмови, де це потрібно.'),
         ('3. Сторонні сервіси, бібліотеки та передавання даних',
          'Програма використовує сторонні бібліотеки з відкритим кодом (їхній перелік і ліцензії — у файлі '
          'THIRD_PARTY_NOTICES.txt та у вікні «Про програму / Ліцензія») і може звертатися до сторонніх '
          'онлайн-сервісів. Wikipedia: слова та назви, виділені з розпізнаної мови в режимі прозорості, '
          'надсилаються туди як текстовий пошуковий запит (звук не надсилається); текст Вікіпедії поширюється '
          'за ліцензією CC BY-SA 4.0. MET Norway: для погоди надсилаються координати обраного вами міста і, як '
          'при будь-якому запиті в інтернет, ваша IP-адреса (дані — CC BY 4.0, «Based on data from MET '
          'Norway»). Telegram Bot API: лише з вашим особистим токеном бота; туди надсилаються стікери, які ви '
          'створюєте. Токен зберігається у файлі pet_config.json відкритим текстом, тому не передавайте цей '
          'файл іншим людям. Ці сервіси належать їхнім власникам, діють за своїми умовами та політиками '
          'конфіденційності, можуть змінитися або перестати працювати; ви самі відповідаєте за дотримання їхніх '
          'умов. Режим перекладача та розпізнавання музики в цій збірці недоступні. Автор не пов’язаний зі '
          'сторонніми сервісами і не відповідає за них.'),
         ('4. Ліцензія, вихідний код, графіка',
          'Вихідний код Програми відкритий і доступний у репозиторії проєкту; повний текст GPL v3 — у файлі '
          'LICENSE. Оплата за скомпільовану збірку — це оплата за пакування, збирання та підтримку, а не за '
          'права на вихідний код: ви маєте право отримати, змінювати й поширювати код на умовах GPL v3. Спрайти '
          '(зображення персонажа) отримані рендером анімацій, створених за допомогою Adobe Mixamo; вихідні '
          '3D-файли (FBX) до репозиторію та збірки не входять. Mixamo та Adobe — торгові марки Adobe Inc.; '
          'автор із ними не пов’язаний. Назви й торгові марки інших компаній належать їхнім власникам.'),
         ('5. Показники системи',
          'Температура процесора й відеокарти, попередження про перегрів та інші показники є приблизними й не '
          'замінюють спеціалізовані програми та діагностику. Автор не відповідає за пошкодження обладнання та '
          'втрату даних.'),
         ('6. Обмеження відповідальності',
          'У максимальній мірі, дозволеній чинним законом, автор не несе відповідальності за будь-які прямі й '
          'непрямі збитки, упущену вигоду, втрату даних і шкоду, що виникли через використання або неможливість '
          'використання Програми, навіть якщо його попередили про можливість таких наслідків. Ніщо в цих умовах '
          'не обмежує відповідальність там, де закон не допускає її обмеження.'),
         ('7. Прийняття умов',
          'Встановивши або запустивши Програму, ви підтверджуєте, що прочитали ці умови та погоджуєтеся з ними. '
          'Якщо не погоджуєтеся — не використовуйте Програму.')]),
  'en': ('TERMS OF USE AND DISCLAIMER',
        'Close',
        [('1. The Program is provided “as is”',
          'Architectus (the “Program”) is free software distributed under the GNU GPL version 3 (or any later '
          'version). The Program is provided “as is”, WITHOUT ANY WARRANTY of any kind, express or implied, '
          'including warranties of merchantability, fitness for a particular purpose, uninterrupted operation '
          'and freedom from errors. You use the Program at your own risk.'),
         ('2. Microphone, system sound, keyboard, screen and clipboard',
          'The Program may use the microphone and system sound (transparency mode), watch your typing in order '
          'to fix the keyboard layout, take screenshots and temporarily use the clipboard. Typing tracking '
          '(layout_fix) and selected-text tracking (selection_fix) are on by default and work in any window; '
          'what you type is not saved or sent anywhere, it stays in memory only while you type a line. To read '
          'selected text, the Program briefly presses Ctrl+C and then restores the previous clipboard contents. '
          'You can turn these features off in pet_config.json (layout_fix = false, selection_fix = false). The '
          'Program also watches the Downloads folder to tell you when a download has finished (download_watch = '
          'false turns it off). In transparency mode sound is recognized on your computer (Whisper model, MIT '
          'licence) and is not sent to the internet. A screenshot is taken only when you select an area '
          'yourself. You are responsible for making sure that your use of these features complies with the law, '
          'including laws on the privacy of communications and conversations, on recording and eavesdropping, '
          'and on personal data protection. Do not enable transparency mode without the consent of all '
          'participants of a conversation where consent is required.'),
         ('3. Third-party services, libraries and data transfer',
          'The Program uses third-party open-source libraries (listed with their licences in '
          'THIRD_PARTY_NOTICES.txt and in the “About / Licence” window) and may contact third-party online '
          'services. Wikipedia: words and names picked out of recognized speech in transparency mode are sent '
          'there as a text search query (no sound is sent); Wikipedia text is licensed under CC BY-SA 4.0. MET '
          'Norway: for the weather, the coordinates of the city you chose and, as with any internet request, '
          'your IP address are sent (data under CC BY 4.0, “Based on data from MET Norway”). Telegram Bot API: '
          'only with your own bot token; the stickers you create are sent there. The token is stored in '
          'pet_config.json as plain text, so do not give this file to other people. These services belong to '
          'their owners, are governed by their own terms and privacy policies, and may change or stop working; '
          'you are responsible for complying with their terms. Translator mode and music recognition are not '
          'available in this build. The author is not affiliated with third-party services and is not '
          'responsible for them.'),
         ('4. Licence, source code, artwork',
          'The Program’s source code is open and available in the project repository; the full text of the GPL '
          'v3 is in the LICENSE file. Payment for the compiled build is payment for packaging, building and '
          'support, not for rights to the source code: you are entitled to obtain, modify and redistribute the '
          'code under the GPL v3. The sprites (character images) are renders of animations created with Adobe '
          'Mixamo; the original 3D files (FBX) are not part of the repository or the build. Mixamo and Adobe '
          'are trademarks of Adobe Inc.; the author is not affiliated with them. Other company names and '
          'trademarks belong to their owners.'),
         ('5. System readings',
          'CPU and GPU temperatures, overheating warnings and other readings are approximate and do not replace '
          'dedicated tools and diagnostics. The author is not responsible for hardware damage or data loss.'),
         ('6. Limitation of liability',
          'To the maximum extent permitted by applicable law, the author is not liable for any direct or '
          'indirect damages, lost profits, loss of data or harm arising from the use of or inability to use the '
          'Program, even if advised of the possibility of such consequences. Nothing in these terms limits '
          'liability where the law does not allow it to be limited.'),
         ('7. Acceptance of the terms',
          'By installing or running the Program you confirm that you have read and agree to these terms. If you '
          'do not agree, do not use the Program.')])}

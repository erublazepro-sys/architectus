import math


# ----------------------------------------------------------------------------
# Исправление неправильной раскладки (как Punto Switcher)
# ----------------------------------------------------------------------------
# --- FIX-CORE-BEGIN (без Qt: что набрано и «не та ли раскладка») ---
# Идея как у Punto Switcher: слежу за физическими клавишами. Для каждой клавиши
# знаю, какая буква получилась бы на английской и на русской раскладке, поэтому
# слово можно «перевести» без всяких словарей перевода — просто нажать те же
# клавиши на другой раскладке. Решаю, что раскладка не та, по тому, на какой из
# двух раскладок слово больше похоже на настоящее русское / английское.
_EN_LOW = ("`1234567890-=", "qwertyuiop[]", "asdfghjkl;'", "zxcvbnm,./")
_EN_UP = ('~!@#$%^&*()_+', "QWERTYUIOP{}", 'ASDFGHJKL:"', "ZXCVBNM<>?")
_RU_LOW = ("ё1234567890-=", "йцукенгшщзхъ", "фывапролджэ", "ячсмитьбю.")
_RU_UP = ('Ё!"№;%:?*()_+', "ЙЦУКЕНГШЩЗХЪ", "ФЫВАПРОЛДЖЭ", "ЯЧСМИТЬБЮ,")
_ROW_VKS = (
    [0xC0] + list(range(0x31, 0x3A)) + [0x30, 0xBD, 0xBB],
    [ord(c) for c in "QWERTYUIOP"] + [0xDB, 0xDD],
    [ord(c) for c in "ASDFGHJKL"] + [0xBA, 0xDE],
    [ord(c) for c in "ZXCVBNM"] + [0xBC, 0xBE, 0xBF],
)
KEY_CHARS = {}   # код клавиши Windows -> {"en": (обычная, с Shift), "ru": (обычная, с Shift)}
for _vks, _el, _eu, _rl, _ru in zip(_ROW_VKS, _EN_LOW, _EN_UP, _RU_LOW, _RU_UP):
    for _i, _vk in enumerate(_vks):
        KEY_CHARS[_vk] = {"en": (_el[_i], _eu[_i]), "ru": (_rl[_i], _ru[_i])}
del _vks, _el, _eu, _rl, _ru, _i, _vk
KEY_CHARS[0xDC] = {"en": ("\\", "|"), "ru": ("\\", "/")}
LETTER_VKS = frozenset(range(0x41, 0x5B))   # на этих клавишах Caps Lock меняет регистр
VK_SPACE = 0x20
VK_BACK = 0x08
# Эти клавиши текст не печатают и ничего не ломают — их просто не замечаем
FIX_IGNORED_VKS = frozenset(
    [0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C, 0x14, 0x90, 0x91,
     0x13, 0x2C, 0x5D] + list(range(0xAD, 0xB8)))

FIX_MIN_LETTERS = 3        # короче этого слово не судим (но оно входит в фразу)
FIX_MAX_LETTERS = 30       # слишком длинные «слова» (ссылки, хеши) не трогаем


def key_char(vk, upper, lang):
    return KEY_CHARS[vk][lang][1 if upper else 0]


def convert_keys(keys, lang):
    """Что получилось бы, если бы те же клавиши были нажаты на раскладке lang."""
    return "".join(" " if vk == VK_SPACE else key_char(vk, up, lang) for vk, up in keys)


def _is_ru_letter(ch):
    return "а" <= ch.lower() <= "я" or ch in "ёЁ"


def _is_en_letter(ch):
    return "a" <= ch.lower() <= "z"


_EN_WORDS = """
the be to of and a in that have it for not on with he as you do at this but his by from they we say her
she or an will my one all would there their what so up out if about who get which go me when make can like
time no just him know take people into year your good some could them see other than then now look only
come its over think also back after use two how our work first well way even new want because any these
give day most us is are was were been has had did said each tell does set three air play small end put
home read hand port large spell add land here must big high such follow act why ask men change went light
kind off need house picture try again animal point mother world near build self earth father head stand own
page should country found answer school grow study still learn plant cover food sun four between state keep
eye never last let thought city tree cross farm hard start might story saw far sea draw left late run while
press close night real life few north open seem together next white children begin got walk example ease
paper group always music those both mark often letter until mile river car feet care second book carry took
science eat room friend began idea fish mountain stop once base hear horse cut sure watch color face wood
main enough plain girl usual young ready above ever red list though feel talk bird soon body dog family
direct pose leave song measure door product black short numeral class wind question happen complete ship
area half rock order fire south problem piece told knew pass since top whole king space heard best hour
better true during hundred five remember step early hold west ground interest reach fast verb sing listen
six table travel less morning ten simple several vowel toward war lay against pattern slow center love
person money serve appear road map rain rule govern pull cold notice voice unit power town fine certain fly
fall lead cry dark machine note wait plan figure star box noun field rest correct able pound done beauty
drive stood contain front teach week final gave green quick develop ocean warm free minute strong special
mind behind clear tail produce fact street inch multiply nothing course stay wheel full force blue object
decide surface deep moon island foot system busy test record boat common gold possible plane dry wonder
laugh thousand ago ran check game shape equate hot miss brought heat snow tire bring yes distant fill east
paint language among hello please thanks sorry message email password login server file folder window
button click error code python script google youtube github telegram discord android phone computer screen
keyboard mouse internet website browser download video photo chat subject regards dear best wishes meeting
tomorrow today yesterday tonight week month summer winter spring autumn weather coffee lunch dinner
breakfast question answer reply forward attach document report project office manager client customer
order price payment invoice account balance bank card number address street building apartment ticket
flight hotel airport train station bus taxi doctor hospital medicine health sport football basketball
tennis movie film series book story news article blog comment share follow friend people everyone anyone
something anything everything nothing someone somebody nobody always sometimes usually never maybe
perhaps probably actually really very much many more most little lot enough too almost quite rather
already yet still just only even ever again together alone around between through under over inside
outside before after during without within against toward upon along across behind beyond beside
""".split()

_RU_WORDS = """
и в не на я быть он с что а по это она этот к но они мы как из у который то за свой весь год от так о
для ты же все тот мочь вы человек такой его только или ещё бы себя один уж до уже если время когда нет
другой даже ни вот говорить наш мой знать стать при чем очень два где там сказать каждый после без потом
большой хороший новый первый жизнь день рука работа слово место лицо друг глаз вопрос дом сторона страна
мир случай голова ребёнок сила конец вид система часть город дело отношение женщина земля решение машина
вода война правда деньги история школа ночь девушка мать отец сын дочь брат сестра муж жена привет пока
здравствуйте спасибо пожалуйста извините добрый вечер утро сегодня завтра вчера сейчас здесь тоже тогда
всегда никогда иногда конечно почему потому зачем сколько какой чей куда откуда можно нужно надо нельзя
хочу могу буду делать сделать идти пойти ехать смотреть видеть слышать думать понять писать читать любить
жить работать играть учить искать ждать звонить купить открыть закрыть начать кончить помочь дать взять
спросить ответить рассказать показать написать получить отправить сообщение письмо телефон компьютер
программа файл папка окно кнопка ошибка пароль сайт интернет сервер экран клавиатура мышь игра музыка фильм
видео фото картинка текст язык предложение число номер час минута секунда неделя месяц лето зима весна
осень погода солнце дождь снег ветер холодный горячий тёплый красивый маленький высокий низкий длинный
короткий старый молодой быстрый медленный простой сложный важный интересный трудный лёгкий правильный
неправильный русский английский делаю делаешь делает делаем делаете делают говорю говоришь говорит говорим
говорят знаю знаешь знает знаем знают хочешь хочет хотим хотите хотят можешь может можем можете могут пишу
пишешь пишет думаю думаешь думает вижу видишь видит иду идёшь идёт здравствуй нормально хорошо плохо отлично
ладно давай посмотри подожди скажи напиши сделай смотри слушай понимаю согласен наверное возможно
обязательно пожалуй вообще просто совсем почти снова опять вместе раньше позже быстро медленно громко тихо
сначала наконец вдруг сразу часто редко дома дорого дёшево далеко близко неправда чтобы которая которое
которые этого этому этим этой этих моего моей твой твоя твоё ваш наши ваши нашего мне меня тебя тебе нас нам
вас вам ему ей им них ним ними себе собой ничего ничто никто никого делаться учиться находиться строиться
называться образование изменение возможность радость скорость городской красный главной нового новому
новыми людьми словами днями работами знание учитель правительство производство общество количество
вопросы вопросов вопросом дела делу делом дома домой домов домами руки рукой рукам руку глаза глазами
головы голову головой жизни жизнью ночи ночью дни днём дней днях люди людей людям людях друзья друзей
друзьям детям дети детей ребята ребят мальчик девочка парень девушка мужчина старик старуха женщины
работу работе работой работы работах время времени временем времена человека человеку человеком
сказал сказала сказали говорил говорила говорили думал думала думали пошёл пошла пошли хотел хотела
хотели мог могла могли знал знала знали видел видела видели стал стала стали было была были буду будет
будем будете будут есть нету нету пить пью пьёшь пьёт спать сплю спишь спит вставать встаю встаёт
одеваться мыться умываться завтракать обедать ужинать готовить готовлю готовит покупать продавать
платить стоить стоит стоят дорогой дешёвый магазин рынок аптека больница врач учитель студент ученик
работник начальник директор компания фирма завод фабрика офис улица площадь дорога мост парк сад лес
река озеро море гора поле небо звезда луна ветка цветок дерево трава птица собака кошка лошадь корова
рыба хлеб молоко мясо сыр масло сахар соль чай кофе вино пиво суп каша яблоко картошка помидор огурец
красный синий зелёный жёлтый чёрный белый серый коричневый розовый оранжевый фиолетовый голубой светлый
тёмный громкий тихий сильный слабый здоровый больной весёлый грустный добрый злой умный глупый
счастливый несчастливый богатый бедный свободный занятой усталый голодный готовый нужный важный
главный первый второй третий четвёртый пятый один два три четыре пять шесть семь восемь девять десять
двадцать тридцать сорок пятьдесят сто тысяча миллион начинается заканчивается получается оказывается
кажется нравится хочется приходится становится случается происходит получилось получится останется
""".split()

_EN_WORDS += """
able accept access accident accurate achieve acid across action active actor actual adapt address adjust admit
adult advance advantage advice affect afraid agency agent agree ahead aim alarm album alive allow almost alone
alphabet although amount ancient angle angry ankle annual apart apple apply approach april arch argue arm army
arrive arrow art artist ask asleep aspect assist assume attack attempt attend attention audience author autumn
average avoid awake award aware awful baby bad bag bake balance ball band bank bar bare barn basic basket
battle beach bean beat bed beer bell belong belt bench bend benefit bike bill bind birth bit bite bitter blame
blank blind block blood blow board boil bone bonus border born borrow boss bother bottle bottom bowl brain
branch brave bread break breath breeze brick bridge brief bright broad broken brother brown brush bubble
budget bunch burn burst business butter button buy cabin cable cake calm camera camp cancel candle candy cap
capital captain career careful cargo carpet case cash castle cat catch cause ceiling celebrate cell century
chain chair chance channel chapter charge charm chart chase cheap cheat cheer cheese chest chicken chief child
chin chip choice choose church circle citizen claim clean clever client cliff climb clock cloth cloud club clue
coach coast coat collect college column comb comfort command company compare compete concern concert conduct
confirm connect consider contact contest control cook cool copy corner cost cotton couch count couple courage
court cousin crack craft crash crazy cream create credit crew crime crowd crown cruel crush cup curve custom
cute cycle daily damage dance danger date daughter dead deal death debate debt decade deck degree delay
delete deliver demand deny depend depth desert design desk detail detect diary diet differ dig dinner dirt
dirty disaster discuss disease dish distance divide doctor dollar donkey double doubt down dozen draft dream
dress drink drop drum duck dust duty eager eagle ear earn easy edge edit effect effort egg elbow elder
elect electric elephant else empty enemy energy engine enjoy enter entire entry equal escape estate evening
event evidence exact exchange excite excuse exercise exist expand expect expert explain express extra fabric
fail fair faith fake false fame fancy fan fashion fat fault favor fear feather fee fever fiber fight file film
finger finish fit flag flame flash flat flavor flight float flood floor flour flow flower fold forest forget
fork form fortune forward frame fresh fridge frog fruit fuel fun funny furniture future gain garden garlic
gas gate gather gear general gentle gift giraffe glad glass glove goal goat goose grab grade grain grand
grass gravity great greet grey grip guard guess guest guide guitar gun habit hair hall hammer handle happy
harbor harm hat hate hawk heart heavy hello help hero hide hill hint hire history hobby hole honest honey
hook hope horn host hotel hungry hunt hurry hurt husband ice image imagine impact improve include income
indeed industry inform injury ink insect inside insist invite iron issue item jacket jar jaw jeans job join
joke journal joy judge juice jump jungle junior jury justice keen key kick kid kill kiss kit kitchen knee
knife knock label lack ladder lady lake lamp lane laptop laser lazy leader leaf leak lease leather lecture
leg lemon lend length lesson letter level liar lie lift limit line lion lip liquid listen live load loan lock
lodge log lonely lose loud lovely lower luck lunch lung magic mail major male mall manage manner many marble
margin market marry mask mass master match material matter meal mean meat media medical medium melt member
memory mental mention menu mercy merge mess metal method middle milk million mine minor mirror mission mistake
mix mobile model modern moment monitor monkey month mood moral motion motor mouth move movie much mud muscle
museum mushroom mutual mystery nail name narrow nation native nature navy neat neck needle neighbor nerve nest
net neutral nice nobody noise none noon normal nose novel nurse nut oak obey observe obtain occur offer officer
oil old olive onion option orange organ origin outer oven owner oxygen pack pain pair palace palm panel paper
parent park party pasta path patient pause pay peace peach pear pen penny pepper perfect period permit pet
phase phrase physical piano pick pie pilot pin pink pipe pitch pizza place planet plastic plate platform
pleasure plenty pocket poem poet poison polar pole police policy polite pond pool poor popular pork post pot
potato pour powder practice praise pray prefer prepare present pretty prevent price pride prince print prior
prison private prize process profit program promise proof proper protect proud prove public pudding pump
punish pupil purple purpose push puzzle quarter queen quiet quit quote rabbit race radio rail raise range rare
rate raw razor reach react reader reason receive recent recipe reduce reflect refuse region regret relax
release relief rely remain remind remote remove rent repair repeat replace report rescue resist resource
respect result retire return reveal review reward rhythm rice rich ride ring rise risk rival roast robot roll
roof root rope rose rough round route row royal rubber rude rug rush sad safe sail salad salary sale salt same
sand sauce save scale scene schedule scheme score scratch screw sea seal search season seat secret section
security seed select sell send senior sense sentence series serious servant session settle shadow shake shall
share sharp sheep sheet shelf shell shift shine shirt shock shoe shoot shop shore shoulder shout show shower
shut sick side sight sign signal silence silk silly silver similar sink sister site size skill skin skirt sky
sleep slice slide slip smart smell smile smoke smooth snake soap social sock soft soil soldier solid solve
sort sound soup sour source spare speak speech speed spend spider spirit split spoon spot spread square
squeeze stable staff stage stamp standard stare steak steal steel stem stick stiff stomach stone storm
strange stream stress stretch strike string strip stroke student style subject succeed sudden sugar suggest
suit summit supply support suppose surprise survey swallow swear sweat sweet swim swing switch sword symbol
tale talent tank tape target task taste tax tea team tear tell temple tend tennis tent term text thank theme
theory thick thin thing thirst thread threat throat throw thumb thunder tide tidy tie tiger tight till timber
tiny tip title toast today toe toilet tomato tone tongue tool tooth topic total touch tough tour towel tower
toy trace track trade traffic trail train transfer trap trash tray treat trend trial tribe trick trip
trouble truck trust truth tube tune tunnel turn twice twin twist type ugly uncle under union unique unite
upper upset urban urge useful valley value van vast vegetable vehicle victory view village violin virtue
visit vital voice volume vote wage wagon wall wash waste water wave wealth weapon wear weigh welcome whale
wheat whisper whistle wide wife wild willing win wine wing winner wire wise wish witness woman wonder wool
worry worth wrap wrist write wrong yard yawn yellow youth zebra zero zone
""".split()

_RU_WORDS += """
абсолютно автор адрес актёр альбом ангел апельсин арбуз архитектор атмосфера аэропорт баланс банан банк
барабан бассейн батарея бегать безопасность белый берег билеты битва благодарю близкий блокнот блюдо
богатство болото болтать борода борщ бочка брать бросать будущее бумага буква бутылка бывать бюджет вагон
ваза валюта варить вдохновение ведро везде великий верёвка верить вернуться вертолёт весёлый вечеринка вещь
взрослый виден вирус висеть вместо вниз внимание водитель возвращаться воздух возраст волосы волна
воспоминание восток вперёд впервые вредный всё встретить вход выбирать выбор выглядеть выдать выезд выигрыш
вымыть высота выступление выход газета галерея гвоздь гибкий глава глубокий гнев говядина голод голос
гонка горизонт горло горячий господин гость град гражданин грамота граница гриб гром группа грузовик грусть
губа гулять густой давно дальше дама данные дарить дата дача двигатель двор дворец девяносто дедушка действие
деликатный делить демократия деревня держать детство дефицит диван диета дикий дисциплина длина добавить
добро доверие доктор долг должен доказать доллар долина дополнительный достать достижение доход доцент драка
дракон древний дружба дух духи душа душно дым дыхание дядя единица ежедневно жаль жанр жара желание железо
жених жертва живот животное жидкость жилой житель журнал забывать заведение завидовать зависеть задача
задний задание заинтересован закон залив замечательный занятие запад запах записка запись запрос зарплата
заседание заслуживать заставлять затем защита заявление звать звонок здание здоровье зелёный зеркало
злость знакомый знамя значит золото зуб игрушка идея извинение изображение изучать икона иллюзия именно
империя имя индустрия институт инструмент интерес информация искусство испытание исследование использовать
итог кабинет каждый казаться календарь камень камера канал капитан карман карта карточка кассета катастрофа
качество квартира килограмм кино километр кирпич кислый клавиша классный клиент климат клуб ключ книга
коллега колено колесо количество командир комедия комментарий компания комплект конкурс контакт контроль
конфета концерт корабль коридор корень корзина коробка король косой космос костюм кость котлета край красота
крепкий кресло крик кризис кровать кровь круг кружка крыло крыша кубок кукла культура купить курс курсы
кусок кухня лагерь ладонь лампа ландшафт лёд лекарство лента лестница лётчик лидер линия лист литература
лифт лишний лодка ложь локоть ломать лопата лошадь луч любимый любовь любопытный магазин магнит майка
макароны максимум маленький мальчик мама манера марка маршрут масса масло математика матч машина медаль
медленный медицина мелодия мемориал меню мера металл метод метро механизм мешать милиция миллиард мимо
минимум министр мнение многие множество модель молодёжь молоко молчать момент монета монитор море мост
мотор мощность мудрый музей мусор мучить мышление мягкий набор наверх навсегда над надежда надпись надёжный
наизусть найти накануне налево налог наливать намного наоборот напиток направление напротив народ нарушение
население наследство настроение наука находить национальный начальство небольшой небо невозможный невеста
недавно недостаток неизвестный некоторый нелёгкий немного необходимо неожиданный несколько нести нефть
нигде низкий никакой новость нога нож номер норма носить нота ночной нужда обед обезьяна обеспечить
обещание обида облако обложка обмен обнимать оборона образ обстановка общий объект объём обычный обязанность
овощ огонь огромный огурец одежда один однажды ожидание озеро окно окружать октябрь олимпиада омлет опасный
операция описание оплата опыт организация оригинал оркестр осень осмотр основа особый оставаться остров
осторожно остановка острый отвечать отдел отдых отдельный отец открытка отличный отметка относиться отпуск
отрицать отряд отсутствие отчёт очередь очки ошибаться павлин пакет палец память панель папа парад пара
парк парта партия пассажир пастух пауза пейзаж пенсия перебивать перевод перемена переписка переход период
перо песня песок петух печать пещера пианино пиджак пирог письмо питание плакат план планета пластинка
платок площадка плечо плита плохой плыть победа повар поведение повод повторять погода погреб подарок
подвиг поддержка подпись подруга подсказка подушка пожар пожилой позиция показывать покой покупка поле
полиция политика полка полный половина положение полоса полотенце полчаса польза пользоваться помощь помнить
понедельник поощрять попытка порядок посёлок после последний поставить постель поступок потолок похожий
почва почта поэт появиться право праздник предмет предприятие председатель представить преимущество
прекрасный преподаватель прибор привычка пригласить приезд признак прилететь примерно принимать природа
приятный проблема проводить программа продавец продукт проект произведение происходить пройти прокат
промышленность пропуск просьба против профессия прочий проходить процент процесс прощать прыгать психолог
птица публика пункт пустой путь пуговица пыль пятно работник рабочий равный радио радость разбирать развитие
различный размер разница разрешение район ракета ранний расписание расстояние расти расход рассказ растение
ребро режим результат река рекомендация религия ремонт республика ресурс решать ритм рисунок рифма робот
родина родитель рождение розовый роль роман ромашка россия рост рот рубль ручей рынок рюкзак рядом
""".split()

# Частые слова, которые и сами по себе — «настоящие» (сразу считаем, что с раскладкой всё в порядке)
_COMMON = {"en": frozenset(_EN_WORDS), "ru": frozenset(_RU_WORDS)}


# Технические и «служебные» слова, которые вообще-то набирают на английской раскладке
# и переводить их не надо (при проверке считаются нормальными словами)
_EN_KEEP = """
abc xyz asdf asdfgh asdfghjkl qwe qwer qwert qwerty qwertyuiop zxc zxcv zxcvb zxcvbn wasd lol omg wtf btw imo
fyi brb idk smh thx pls plz lmao rofl http https www html css xml json yaml toml csv pdf doc docx txt png jpg
jpeg gif svg mp3 mp4 avi mkv zip rar exe dll bat cmd iso apk ipa dmg api sdk cli gui url uri uuid sql nosql
npm pip git ssh ftp sftp tcp udp dns vpn lan wan wifi usb hdmi ssd hdd cpu gpu ram rom bios linux ubuntu
debian fedora macos ios nginx docker kubernetes bash zsh vim emacs sudo root admin localhost python java
javascript typescript kotlin swift rust golang ruby perl php scala lua dart matlab react angular vue svelte
numpy pandas scipy flask django pyqt blender unity unreal godot github gitlab google youtube telegram
discord whatsapp viber skype zoom slack steam nvidia radeon intel ryzen geforce rtx iphone ipad android
windows microsoft apple samsung xiaomi huawei amazon netflix spotify facebook twitter instagram tiktok
reddit wikipedia
""".split()
_COMMON["en"] = _COMMON["en"] | frozenset(_EN_KEEP)


class _CharModel:
    """Модель «насколько строка похожа на слово языка»: как часто в словаре за двумя
    буквами идёт третья (с запасным вариантом по одной букве и по частоте самой буквы).
    Чем больше число — тем больше строка похожа на настоящее слово."""

    def __init__(self, words, is_letter):
        self.c3, self.c2, self.c1 = {}, {}, {}
        for w in words:
            w = w.lower()
            if not w or not all(is_letter(c) for c in w):
                continue
            seq = "^^" + w + "$"
            for i in range(2, len(seq)):
                c = seq[i]
                r3 = self.c3.setdefault(seq[i - 2:i], {})
                r3[c] = r3.get(c, 0) + 1
                r2 = self.c2.setdefault(seq[i - 1], {})
                r2[c] = r2.get(c, 0) + 1
                self.c1[c] = self.c1.get(c, 0) + 1
        self.total1 = float(sum(self.c1.values()))
        self.size = float(len(self.c1)) + 1.0
        self.tot3 = {h: float(sum(r.values())) for h, r in self.c3.items()}
        self.tot2 = {h: float(sum(r.values())) for h, r in self.c2.items()}

    @staticmethod
    def _wb(rows, tots, h, c, lower):
        row = rows.get(h)
        if not row:
            return lower
        kinds = float(len(row))
        return (row.get(c, 0) + kinds * lower) / (tots[h] + kinds)

    def _p(self, h2, c):
        p1 = (self.c1.get(c, 0) + 0.5) / (self.total1 + 0.5 * self.size)
        p2 = self._wb(self.c2, self.tot2, h2[1], c, p1)
        return self._wb(self.c3, self.tot3, h2, c, p2)

    def score(self, word):
        seq = "^^" + word.lower() + "$"
        total = 0.0
        for i in range(2, len(seq)):
            total += math.log(self._p(seq[i - 2:i], seq[i]))
        return total / (len(seq) - 2)


_MODELS = {}


def _model(lang):
    m = _MODELS.get(lang)
    if m is None:
        if lang == "ru":
            m = _MODELS[lang] = _CharModel(_RU_WORDS, _is_ru_letter)
        else:
            m = _MODELS[lang] = _CharModel(_EN_WORDS, _is_en_letter)
    return m


_RU_VOWELS = "аеёиоуыэюя"
_EN_VOWELS = "aeiouy"


def _max_run(text, vowels, want_vowel):
    best = cur = 0
    for ch in text:
        if (ch in vowels) == want_vowel:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def _structure_ok(word, lang):
    """Грубые правила: бывают ли вообще такие слова (есть гласная, нет кучи согласных подряд...)."""
    w = word.lower()
    if lang == "ru":
        if not any(c in _RU_VOWELS for c in w):
            return False
        if w[0] in "ьъы":
            return False
        if _max_run(w, _RU_VOWELS + "ьъ", False) > 4 or _max_run(w, _RU_VOWELS, True) > 3:
            return False
        for i, ch in enumerate(w):
            if ch == "ь" and (i == 0 or w[i - 1] in _RU_VOWELS or w[i - 1] in "ьъ"):
                return False
            if ch == "ъ" and (i == 0 or i + 1 >= len(w) or w[i + 1] not in "еёюя"
                              or w[i - 1] in _RU_VOWELS):
                return False
        if any(ch * 3 in w for ch in set(w)):
            return False
        return True
    # английский
    has_vowel = False
    for i, ch in enumerate(w):
        if ch in "aeiou" or (ch == "y" and i > 0):
            has_vowel = True
            break
    if not has_vowel:
        return False
    if _max_run(w, "aeiouy", False) > 5 or _max_run(w, "aeiouy", True) > 4:
        return False
    if "q" in w and "qu" not in w:
        return False
    if any(ch * 3 in w for ch in set(w)):
        return False
    return True


# Пороги подобраны на примерах: «чужая» строка должна быть явно на слово похожа,
# а то, что реально на экране, — явно не похоже
FIX_SCORE_OTHER = -3.6      # насколько «слово» должен выглядеть вариант на другой раскладке
FIX_SCORE_MARGIN = 1.2      # и насколько он лучше того, что сейчас на экране


def judge_token(keys, lang):
    """Одно слово (клавиши без пробела), набранное на раскладке lang.
    "wrong"  — похоже, раскладка не та и слово надо перевести
    "ok"     — всё в порядке (или это вообще не слово: числа, ссылки, код)
    "unsure" — слишком коротко/пусто, чтобы судить"""
    other = "ru" if lang == "en" else "en"
    is_alt = _is_ru_letter if other == "ru" else _is_en_letter
    is_cur = _is_en_letter if lang == "en" else _is_ru_letter
    alt = [key_char(vk, up, other) for vk, up in keys]
    cur = [key_char(vk, up, lang) for vk, up in keys]
    a, b = 0, len(keys)
    # знаки препинания по краям (скобки, точка в конце) — не часть слова
    while a < b and not is_alt(alt[a]):
        a += 1
    while b > a and not is_alt(alt[b - 1]):
        b -= 1
    core_alt = "".join(alt[a:b])
    if not core_alt:
        return "unsure"
    if not all(is_alt(ch) for ch in core_alt):
        return "ok"                      # внутри цифры/знаки — это не слово
    if len(core_alt) > FIX_MAX_LETTERS:
        return "ok"
    ups = [up for _vk, up in keys[a:b]]
    if len(ups) > 1 and any(ups[1:]) and not all(ups):
        return "ok"                      # вроде camelCase — это код, а не слово
    core_cur = "".join(cur[a:b])
    cur_clean = core_cur.replace("'", "") if lang == "en" else core_cur
    cur_is_word_chars = all(is_cur(ch) for ch in cur_clean)
    cur_l = cur_clean.lower()
    if cur_is_word_chars and cur_l in _COMMON[lang]:
        return "ok"
    if len(core_alt) < FIX_MIN_LETTERS:
        return "unsure"
    if not _structure_ok(core_alt, other):
        return "ok"
    s_alt = _model(other).score(core_alt)
    s_cur = _model(lang).score(cur_l) if cur_is_word_chars and cur_l else -9.0
    if core_alt.lower() in _COMMON[other] and s_cur < s_alt:
        return "wrong"
    if s_alt >= FIX_SCORE_OTHER and s_alt - s_cur >= FIX_SCORE_MARGIN:
        return "wrong"
    return "ok"


FIX_SHOW = "show"      # надо показать/обновить вопрос
FIX_CLEAR = "clear"    # вопрос надо убрать


class TypoTracker:
    """Помнит, что набрано в текущей строке текущего окна, и после каждого слова
    решает, не пора ли спросить «перевести?». Ничего никуда не записывает —
    буфер живёт только в памяти и стирается при Enter, клике, смене окна и т.п."""

    def __init__(self):
        self.hwnd = 0
        self.lang = None
        self._wipe()

    def _wipe(self):
        self.keys = []        # [(код клавиши, с большой буквы ли)] всё набранное в строке
        self.tok = 0          # где в keys начинается текущее слово
        self.base = 0         # откуда может начаться «каша» (после последнего нормального слова)
        self.run = None       # где в keys начинается каша, которую предлагаем перевести
        self.muted = False    # ответили «Нет» — до сброса строки больше не спрашиваем

    @property
    def active(self):
        return self.run is not None

    def reset(self):
        was = self.active
        self._wipe()
        return was

    def mute(self):
        self.run = None
        self.muted = True

    def pending_keys(self):
        return self.keys[self.run:] if self.run is not None else []

    def feed(self, vk, shift, caps, mods, hwnd, lang):
        """Одно нажатие. Возвращает FIX_SHOW, FIX_CLEAR или None."""
        out = None
        if hwnd != self.hwnd or lang != self.lang:
            if self.reset():
                out = FIX_CLEAR
            self.hwnd, self.lang = hwnd, lang
        if lang is None or mods:
            return FIX_CLEAR if (self.reset() or out) else None

        if vk in KEY_CHARS:
            upper = bool(shift) != (bool(caps) and vk in LETTER_VKS)
            self.keys.append((vk, upper))
            return FIX_SHOW if self.run is not None else out

        if vk == VK_BACK:
            if self.keys:
                self.keys.pop()
            self.tok = 0
            for i in range(len(self.keys) - 1, -1, -1):
                if self.keys[i][0] == VK_SPACE:
                    self.tok = i + 1
                    break
            self.base = min(self.base, len(self.keys))
            if self.run is not None:
                if len(self.keys) <= self.run:
                    self.run = None
                    return FIX_CLEAR
                return FIX_SHOW
            return out

        if vk == VK_SPACE:
            self.keys.append((VK_SPACE, False))
            token = self.keys[self.tok:len(self.keys) - 1]
            self.tok = len(self.keys)
            if self.muted:
                return out
            verdict = judge_token(token, lang) if token else "unsure"
            if verdict == "wrong":
                if self.run is None:
                    self.run = self.base
                return FIX_SHOW
            if verdict == "ok":
                self.base = len(self.keys)
                if self.run is not None:
                    self.run = None
                    return FIX_CLEAR
                return out
            return FIX_SHOW if self.run is not None else out

        # Enter, Tab, стрелки, Esc и всё остальное — строка кончилась или курсор ушёл
        return FIX_CLEAR if (self.reset() or out) else None
# --- Выделенный текст: «перевести» то, что питомец сам не заметил ---
REV_CHARS = {"en": {}, "ru": {}}   # символ -> (код клавиши, с Shift ли)
for _vk, _d in KEY_CHARS.items():
    for _lg in ("en", "ru"):
        for _i, _ch in enumerate(_d[_lg]):
            REV_CHARS[_lg].setdefault(_ch, (_vk, bool(_i)))
del _vk, _d, _lg, _i, _ch
SEL_MAX_CHARS = 1000        # длиннее выделение не трогаем


def selection_lang(text):
    """На какой раскладке набран выделенный текст: "ru" / "en" / None (смесь, чужие буквы, нет букв)."""
    ru = sum(1 for ch in text if _is_ru_letter(ch))
    en = sum(1 for ch in text if _is_en_letter(ch))
    if (ru and en) or not (ru or en):
        return None
    lang = "ru" if ru else "en"
    for ch in text:
        if ch.isalpha() and ch not in REV_CHARS[lang]:
            return None                   # і, ї, є, умляуты и т.п. — это не «каша из клавиш»
    return lang


def convert_text(text, lang):
    """Тот же текст, как если бы те же клавиши были нажаты на другой раскладке.
    Символы, которых нет на клавишах (переносы строк и т.п.), остаются как есть."""
    other = "ru" if lang == "en" else "en"
    out = []
    for ch in text:
        hit = REV_CHARS[lang].get(ch)
        out.append(key_char(hit[0], hit[1], other) if hit else ch)
    return "".join(out)


_SEL_EDGE = ".,!?;:()\"'"


def judge_selection(text, lang, always=False):
    """Стоит ли предлагать перевести выделенный текст. Тут мягче, чем при наборе: человек сам
    выделил кусок, значит, ему кажется, что там каша. Но обычный текст на нормальной раскладке
    (выделил, чтобы скопировать) не трогаем — иначе вопрос выскакивал бы после каждого выделения."""
    if always:
        return True
    other = "ru" if lang == "en" else "en"
    is_alt = _is_ru_letter if other == "ru" else _is_en_letter
    is_cur = _is_ru_letter if lang == "ru" else _is_en_letter
    wrong = ok = 0
    toks = text.split()
    for tok in toks:
        keys = [REV_CHARS[lang][ch] for ch in tok if ch in REV_CHARS[lang]]
        if len(keys) != len(tok):
            ok += 1
            continue
        verdict = judge_token(keys, lang)
        if verdict == "unsure":
            # короткое слово (1–2 буквы): «неправильное», если на другой раскладке это частое слово
            alt_l = convert_text(tok, lang).strip(_SEL_EDGE).lower()
            if alt_l and alt_l in _COMMON[other] and tok.strip(_SEL_EDGE).lower() not in _COMMON[lang]:
                wrong += 1
            continue
        if verdict == "wrong":
            wrong += 1
        else:
            ok += 1
    if wrong == 0:
        # одно слово судим ещё и мягче: оно не обязано быть в словаре, достаточно, чтобы
        # на другой раскладке оно выглядело как слово заметно лучше, чем сейчас
        if len(toks) == 1:
            tok = toks[0]
            alt = convert_text(tok, lang).strip(_SEL_EDGE)
            cur = tok.strip(_SEL_EDGE)
            if (len(alt) >= 2 and all(is_alt(c) for c in alt) and _structure_ok(alt, other)
                    and not any(c in cur for c in './\\_@')):
                s_alt = _model(other).score(alt)
                s_cur = _model(lang).score(cur.lower()) if cur and all(is_cur(c) for c in cur) else -9.0
                return s_alt >= -4.8 and s_alt - s_cur >= 0.3
        return False
    return wrong * 2 >= wrong + ok

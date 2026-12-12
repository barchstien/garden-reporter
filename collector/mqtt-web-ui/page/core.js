/* The page of mqtt-web-ui: it shows the heat pumps of the house and changes their settings. RULES.md describes it ("The page").

   The page keeps nothing by itself: the service that serves it follows the units and stores their schedule. The page
   - receives every change on 1 connection that it keeps open (GET events): 1 line per change, and 1 line every 10 seconds,
     which also tells the page that the service is there;
   - sends each button press as 1 request (POST api/units/<address>/set ...) and shows the new value with the word "sending"
     until the service says what the unit made of it;
   - remembers the theme and the language through 2 cookies that the service sets (POST prefs?theme=owls). The page never
     writes them itself: Safari drops a cookie written by a script after 7 days, not one set by the server.

   index.html holds several themes. A theme is a style sheet (<style data-theme="id">), the markup of the page
   (<script type="text/html" data-theme-body="id">) and, when something is drawn by code, a function given to App.theme('id', fn).
   One theme is shown at a time: its style sheet is switched on and its markup is copied into <div id="app">.
   Changing the theme replaces both in place; the state below is kept, so the new look shows the same values.

   The markup is plain HTML. It talks to this script with attributes:
     data-i18n="key"          text of the element, in the current language
     data-text="name"         a value of the selected unit (local, setpoint, mode, next, age, lqi, name...)
     data-action="name:arg"   a click runs the action; the element gets the class is-active when it reflects the state
     data-edit="time"         the <input> of the schedule editor
     data-show="cond"         shown only when the condition holds (prefix ! to negate)
     <template data-each="units|schedules|history|editdays|themes"> ... {{field}} ... </template>
   The <body> also gets classes: mode-heat, is-frost, is-offline, is-noserver, is-noanswer, is-stale, is-pending, is-editing,
   sp-off, view-main, lang-fr. */
(function () {
  'use strict';

  var T = {
    en: {
      measured: 'Measured', measuredLong: 'Measured temperature', targetLong: 'Target temperature',
      mode: 'Mode', m_off: 'Off', m_heat: 'Heat', m_cool: 'Cool', m_dry: 'Dry', m_fan_only: 'Fan only', m_auto: 'Auto',
      ms_off: 'Off', ms_heat: 'Heat', ms_cool: 'Cool', ms_dry: 'Dry', ms_fan_only: 'Fan', ms_auto: 'Auto',
      autoNote: 'Auto mode, chosen with the remote control', frost: 'Frost protection', frostBtn: 'Frost protection 10\u00a0°C',
      fan: 'Fan speed', f_low: 'Low', f_medium: 'Medium', f_high: 'High', f_auto: 'Auto',
      flap: 'Air direction', fl_swing: 'Swing', fl_1: 'high', fl_2: 'rather high', fl_3: 'rather low', fl_4: 'low', f_quiet: 'Quiet', more: 'More settings',
      schedule: 'Schedule', schedOn: 'Schedule enabled', next: 'Next', none: 'nothing planned',
      add: 'Add', del: 'Delete', save: 'Save', cancel: 'Cancel', newEntry: 'New entry', editEntry: 'Edit entry',
      time: 'Time', days: 'Days', keep: 'Don’t change', setTemp: 'Set temperature', temp: 'Temperature',
      everyDay: 'every day', weekdays: 'weekdays', weekend: 'weekend', today: 'today', tomorrow: 'tomorrow',
      d: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'], d1: ['M', 'T', 'W', 'T', 'F', 'S', 'S'],
      signal: 'Signal', updated: 'Updated', ago: '{n} min ago', justNow: 'just now',
      history: 'History', src_page: 'this page', src_schedule: 'schedule', src_elsewhere: 'elsewhere',
      sending: 'sending…', offline: 'Zigbee2MQTT is unreachable. The values may be out of date.',
      noServer: 'No connection to the server. The page tries again by itself.',
      noAnswer: 'No answer from this unit', noAnswerShort: 'No answer', noAnswerHelp: 'Is its power on? The page asks again every minute.', lastMsg: 'Last message', retry: 'Ask now',
      ev_lost: 'No answer from the unit', ev_back: 'The unit answers again', src_late: 'schedule, late', waiting: 'Waiting for the unit',
      r_already: 'already set', notAppliedFor: 'not applied: {c}', r_noconf: 'no confirmation', r_notarget: 'no target in this mode',
      r_late: 'more than {d} late', r_frost: 'frost protection', ev_started: 'The service started', nEntries: '{n} schedule entries',
      e_clash: 'Another entry has the same time on one of these days.', e_storage: 'The server could not save the change.',
      e_full: 'The schedule of this unit is full.', e_other: 'The change was not accepted.',
      lastNone: 'No message since the service started', agoH: '{n} h ago', agoD: '{n} days ago', h: 'h',
      serverTime: 'Time of the server', noUnits: 'No heat pump is known yet.',
      controls: 'Settings', k_fan: 'Fan', k_flap: 'Louver',
      theme: 'Theme', th_owls: 'Night owls', th_paper: 'Paper', th_remote: 'Remote control'
    },
    fr: {
      measured: 'Mesurée', measuredLong: 'Température mesurée', targetLong: 'Température de consigne',
      mode: 'Mode', m_off: 'Arrêt', m_heat: 'Chauffage', m_cool: 'Climatisation', m_dry: 'Déshumidification', m_fan_only: 'Ventilation', m_auto: 'Auto',
      ms_off: 'Arrêt', ms_heat: 'Chaud', ms_cool: 'Froid', ms_dry: 'Déshu.', ms_fan_only: 'Ventil.', ms_auto: 'Auto',
      autoNote: 'Mode auto, choisi avec la télécommande', frost: 'Hors gel', frostBtn: 'Hors gel 10\u00a0°C',
      fan: 'Vitesse de ventilation', f_low: 'Faible', f_medium: 'Moyenne', f_high: 'Forte', f_auto: 'Auto',
      flap: 'Direction de l’air', fl_swing: 'Balayage', fl_1: 'haut', fl_2: 'plutôt haut', fl_3: 'plutôt bas', fl_4: 'bas', f_quiet: 'Silence', more: 'Plus de réglages',
      schedule: 'Programme', schedOn: 'Programme actif', next: 'Prochain', none: 'rien de prévu',
      add: 'Ajouter', del: 'Supprimer', save: 'Enregistrer', cancel: 'Annuler', newEntry: 'Nouvelle entrée', editEntry: 'Modifier l’entrée',
      time: 'Heure', days: 'Jours', keep: 'Ne pas changer', setTemp: 'Régler la température', temp: 'Température',
      everyDay: 'tous les jours', weekdays: 'en semaine', weekend: 'week-end', today: 'aujourd’hui', tomorrow: 'demain',
      d: ['lun', 'mar', 'mer', 'jeu', 'ven', 'sam', 'dim'], d1: ['L', 'M', 'M', 'J', 'V', 'S', 'D'],
      signal: 'Signal', updated: 'Mis à jour', ago: 'il y a {n} min', justNow: 'à l’instant',
      history: 'Historique', src_page: 'cette page', src_schedule: 'programme', src_elsewhere: 'ailleurs',
      sending: 'envoi…', offline: 'Zigbee2MQTT est injoignable. Les valeurs peuvent être anciennes.',
      noServer: 'Pas de connexion au serveur. La page réessaie toute seule.',
      noAnswer: 'Cet appareil ne répond pas', noAnswerShort: 'Pas de réponse', noAnswerHelp: 'Est-il sous tension ? La page redemande chaque minute.', lastMsg: 'Dernier message', retry: 'Redemander',
      ev_lost: 'L’appareil ne répond plus', ev_back: 'L’appareil répond à nouveau', src_late: 'programme, en retard', waiting: 'En attente de l’appareil',
      r_already: 'déjà réglé', notAppliedFor: 'non appliqué : {c}', r_noconf: 'pas de confirmation', r_notarget: 'pas de consigne dans ce mode',
      r_late: 'plus de {d} de retard', r_frost: 'hors gel', ev_started: 'Le service a démarré', nEntries: '{n} entrées du programme',
      e_clash: 'Une autre entrée a la même heure un de ces jours.', e_storage: 'Le serveur n’a pas pu enregistrer la modification.',
      e_full: 'Le programme de cet appareil est plein.', e_other: 'La modification n’a pas été acceptée.',
      lastNone: 'Aucun message depuis le démarrage du service', agoH: 'il y a {n} h', agoD: 'il y a {n} jours', h: 'h',
      serverTime: 'Heure du serveur', noUnits: 'Aucune pompe à chaleur n’est connue pour l’instant.',
      controls: 'Réglages', k_fan: 'Vitesse', k_flap: 'Volet',
      theme: 'Thème', th_owls: 'Oiseaux de nuit', th_paper: 'Papier', th_remote: 'Télé\u00ADcommande'
    },
    no: {
      measured: 'Målt', measuredLong: 'Målt temperatur', targetLong: 'Ønsket temperatur',
      mode: 'Modus', m_off: 'Av', m_heat: 'Varme', m_cool: 'Kjøling', m_dry: 'Avfukting', m_fan_only: 'Vifte', m_auto: 'Auto',
      ms_off: 'Av', ms_heat: 'Varme', ms_cool: 'Kjøl', ms_dry: 'Tørk', ms_fan_only: 'Vifte', ms_auto: 'Auto',
      autoNote: 'Auto-modus, valgt med fjernkontrollen', frost: 'Frostsikring', frostBtn: 'Frostsikring 10\u00a0°C',
      fan: 'Viftehastighet', f_low: 'Lav', f_medium: 'Middels', f_high: 'Høy', f_auto: 'Auto',
      flap: 'Luftretning', fl_swing: 'Sving', fl_1: 'høyt', fl_2: 'ganske høyt', fl_3: 'ganske lavt', fl_4: 'lavt', f_quiet: 'Stille', more: 'Flere innstillinger',
      schedule: 'Tidsplan', schedOn: 'Tidsplan aktiv', next: 'Neste', none: 'ingenting planlagt',
      add: 'Legg til', del: 'Slett', save: 'Lagre', cancel: 'Avbryt', newEntry: 'Ny oppføring', editEntry: 'Endre oppføring',
      time: 'Klokkeslett', days: 'Dager', keep: 'Ikke endre', setTemp: 'Sett temperatur', temp: 'Temperatur',
      everyDay: 'hver dag', weekdays: 'hverdager', weekend: 'helg', today: 'i dag', tomorrow: 'i morgen',
      d: ['man', 'tir', 'ons', 'tor', 'fre', 'lør', 'søn'], d1: ['M', 'T', 'O', 'T', 'F', 'L', 'S'],
      signal: 'Signal', updated: 'Oppdatert', ago: 'for {n} min siden', justNow: 'akkurat nå',
      history: 'Historikk', src_page: 'denne siden', src_schedule: 'tidsplan', src_elsewhere: 'annet sted',
      sending: 'sender…', offline: 'Zigbee2MQTT er utilgjengelig. Verdiene kan være utdaterte.',
      noServer: 'Ingen forbindelse til serveren. Siden prøver igjen av seg selv.',
      noAnswer: 'Ingen svar fra denne enheten', noAnswerShort: 'Ingen svar', noAnswerHelp: 'Har den strøm? Siden spør igjen hvert minutt.', lastMsg: 'Siste melding', retry: 'Spør nå',
      ev_lost: 'Enheten svarer ikke lenger', ev_back: 'Enheten svarer igjen', src_late: 'tidsplan, forsinket', waiting: 'Venter på enheten',
      r_already: 'allerede satt', notAppliedFor: 'ikke utført: {c}', r_noconf: 'ingen bekreftelse', r_notarget: 'ingen temperatur i denne modusen',
      r_late: 'mer enn {d} forsinket', r_frost: 'frostsikring', ev_started: 'Tjenesten startet', nEntries: '{n} oppføringer i tidsplanen',
      e_clash: 'En annen oppføring har samme klokkeslett på en av disse dagene.', e_storage: 'Serveren kunne ikke lagre endringen.',
      e_full: 'Tidsplanen for denne enheten er full.', e_other: 'Endringen ble ikke godtatt.',
      lastNone: 'Ingen melding siden tjenesten startet', agoH: 'for {n} t siden', agoD: 'for {n} dager siden', h: 't',
      serverTime: 'Serverens klokke', noUnits: 'Ingen varmepumpe er kjent ennå.',
      controls: 'Innstillinger', k_fan: 'Vifte', k_flap: 'Spjeld',
      theme: 'Tema', th_owls: 'Natt\u00ADugler', th_paper: 'Papir', th_remote: 'Fjern\u00ADkontroll'
    }
  };
  var LOCALE = { en: 'en-GB', fr: 'fr-FR', no: 'nb-NO' };
  var MODES = ['off', 'heat', 'cool', 'dry', 'fan_only'];
  var FANS = ['auto', 'quiet', 'low', 'medium', 'high'];   /* quiet is a fan speed of its own on these units */
  var FLAPS = ['swing', '1', '2', '3', '4'];
  var FROST = 10;                                          /* the target that the page shows while frost protection is on */
  var LOWEST = { heat: 16, cool: 18 }, HIGHEST = 30;       /* the targets that a unit accepts; a unit that dries uses its cooling target */
  /* Delays, in milliseconds */
  var PRESS_PAUSE = 600;      /* a press on − or + is sent when this long passes without another one */
  var FIRST_LINE = 5000;      /* a connection that gives no line for this long: the page says that it has no connection */
  var QUIET = 2.5;            /* the same once a line came, after this many times the delay between 2 lines of the service */
  var RETRY = 5000;           /* between 2 attempts to connect */
  var ANSWER = 10000;         /* how long a request of the page waits for its answer */
  /* A long theme name in one word carries a soft hyphen (­): it shows only where the name must break, in a narrow tile of the chooser.
     The themes, in the order of the theme chooser; the first one is shown by a browser that has no choice remembered. sw: the three colours of its button in the chooser (background, text, accent).
     bar: the colour asked for the browser's own bar on a phone. build.py lists the same ids. */
  var THEMES = [
    { id: 'owls', sw: ['#141d33', '#edf0f7', '#f5b453'], bar: '#0b1120' },
    { id: 'paper', sw: ['#fbf8f0', '#2a2723', '#c4472e'], bar: '#ebe4d4' },
    { id: 'remote', sw: ['#e9e6de', '#33332f', '#de411b'], bar: '#3b4147' }
  ];
  var q = new URLSearchParams(location.search);

  var S = {
    lang: 'en', theme: null, view: 'main',
    sel: null,          /* the Zigbee address of the unit that the page shows */
    order: [],          /* the addresses of the units, in the order of their names */
    units: {},          /* address -> what the page knows of that unit: see blank() */
    link: null,         /* 'ok' when the service reaches Zigbee2MQTT, 'down' when it does not, null until the service says it */
    noServer: false,    /* the page receives nothing from the service */
    clock: null,        /* the time of the service: { t, date, hm, dow }, and at: the time of this browser when it came */
    edit: null,         /* the schedule entry in the editor: { id, time, days, mode, temp, busy } */
    editError: null, schedError: null       /* the code of the last change of the schedule that the service refused */
  };
  var themeHooks = {}, anchor = null, serial = 0, drawing = null;

  function blank(addr) {
    return {
      addr: addr, name: '', rev: -1, present: true,
      mode: null, frost: null, heat: null, cool: null, local: null, fan: null, flap: null,      /* null: the service did not get this value */
      kept: null,                 /* the heating target that the service gives back to the unit after frost protection */
      lqi: null, last: null, marked: false, asking: false,
      sending: [],                /* [setting, value] of each button press that the service is sending, in their order */
      pend: [],                   /* the presses of this page that the service has not acknowledged yet: { id, setting, value, timer } */
      queue: Promise.resolve(),   /* ends when the last request of a press was answered: the next one leaves then */
      asked: false,               /* "Ask now" was pressed here, and the service has not answered yet */
      sched: { rev: -1, on: true, entries: [], next: null, waiting: null },
      switching: {},              /* the switches of the schedule that were pressed here, until the service answers: 'all' or the id of an entry -> { on } */
      hist: []
    };
  }
  var NONE = blank('');           /* what the page shows while the service names no unit */
  function R() { return S.units[S.sel] || NONE; }
  function rec(addr) { return S.units[addr] || (S.units[addr] = blank(addr)); }

  /* ---------- helpers ---------- */
  /* What is remembered: two cookies that the service sets (see remember). Their names say whose they are, because a browser
     sends the cookies of a machine to every port of that machine. */
  var COOKIE = { theme: 'heatpump_theme', lang: 'heatpump_lang' };
  function remembered(key) {
    var m = new RegExp('(?:^|; )' + COOKIE[key] + '=([^;]*)').exec(document.cookie || '');
    return m ? m[1] : null;
  }
  function remember(key, value) {
    call('POST', 'prefs?' + key + '=' + encodeURIComponent(value)).catch(function () { /* the service did not answer: the choice holds for this visit only */ });
  }
  function known(l) { return Object.prototype.hasOwnProperty.call(T, l); }      /* T holds the texts of each language */
  /* An address that names a theme or a language is kept in step with the choice made on the page, so that loading it again shows that choice. */
  function inAddress(key, value) {
    if (!q.get(key)) return;
    try { var url = new URL(location.href); url.searchParams.set(key, value); history.replaceState(null, '', url.href); } catch (e) { /* the address stays */ }
  }
  /* The address wins over what is remembered (?lang=fr shows French without changing what is remembered). */
  function pickLang() {
    var l = q.get('lang') || remembered('lang');
    if (!l) {
      var n = (navigator.language || 'en').toLowerCase();
      l = n.indexOf('fr') === 0 ? 'fr' : (/^(nb|nn|no)/.test(n) ? 'no' : 'en');
    }
    return known(l) ? l : 'en';
  }
  function themeOf(id) { for (var i = 0; i < THEMES.length; i++) if (THEMES[i].id === id) return THEMES[i]; return null; }
  function pickTheme() {
    var t = q.get('theme') || remembered('theme');
    return themeOf(t) ? t : THEMES[0].id;
  }
  /* The style side of a theme: can run before <body> exists, so that the first thing drawn already has the right colours. */
  function paint(id) {
    Array.prototype.forEach.call(document.querySelectorAll('style[data-theme]'), function (st) {
      st.media = (' ' + st.getAttribute('data-theme') + ' ').indexOf(' ' + id + ' ') >= 0 ? 'all' : 'not all';
    });
    document.documentElement.setAttribute('data-theme', id);
    var bar = document.querySelector('meta[name="theme-color"]');
    if (bar) bar.setAttribute('content', themeOf(id).bar);
  }
  /* The markup side of a theme. */
  function mount(id) {
    var app = document.getElementById('app'), src = document.querySelector('script[data-theme-body="' + id + '"]');
    if (app && src) app.innerHTML = src.textContent;
  }
  function tr(k) { var v = T[S.lang][k]; return v === undefined ? k : v; }
  function num(v) { return v == null ? '–' : Number(v).toLocaleString(LOCALE[S.lang], { minimumFractionDigits: 1, maximumFractionDigits: 1 }); }
  function deg(v) { return num(v) + ' °C'; }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
  function flapLabel(v) { return v === 'swing' ? tr('fl_swing') : tr('fl_' + v); }   /* positions 1 to 4 go from high to low */
  function has(list, x) { return list.indexOf(x) >= 0; }

  /* ---------- the values of a unit ---------- */
  /* Which of its 2 targets a unit uses in a mode; null in the modes that have no target to change. */
  function targetKey(mode) { return mode === 'heat' ? 'heat' : (mode === 'cool' || mode === 'dry') ? 'cool' : null; }
  function bounded(key, v) { return Math.min(HIGHEST, Math.max(LOWEST[key], v)); }
  /* What the page shows of a unit: the values that the service got from it, under the values that are being sent.
     These are applied in the order of the presses: first the ones that the service holds (sending), then the ones
     of this page that the service has not acknowledged yet (pend). */
  function eff(r) {
    var e = { mode: r.mode, frost: r.frost === true, heat: r.heat, cool: r.cool, local: r.local, fan: r.fan, flap: r.flap };
    function leaveFrost() { if (e.frost) { e.frost = false; if (r.kept != null) e.heat = r.kept; } }
    r.sending.concat(r.pend.map(function (p) { return [p.setting, p.value]; })).forEach(function (p) {
      var v = p[1], k;
      if (p[0] === 'mode') { leaveFrost(); e.mode = v; }
      else if (p[0] === 'frost') { if (v) { e.mode = 'heat'; e.frost = true; } else leaveFrost(); }
      else if (p[0] === 'target') { k = targetKey(e.mode); if (k && !e.frost) e[k] = v; }
      else if (p[0] === 'fan') e.fan = v;
      else if (p[0] === 'flap') e.flap = v;
    });
    return e;
  }
  function setpoint(e) {
    if (e.frost) return FROST;
    var k = targetKey(e.mode);
    return k && e[k] != null ? e[k] : null;
  }
  function offline() { return !S.noServer && S.link === 'down'; }
  /* Nothing can be sent to a unit while the service, Zigbee2MQTT or the unit itself does not answer. */
  function blocked(r) { return S.noServer || S.link === 'down' || !r.addr || !r.present || r.marked; }
  /* − and + start from the present target: they are locked when the unit has none, or when the service did not get it. */
  function editable(r, e) { return !blocked(r) && !e.frost && setpoint(e) != null; }
  function pending(r) { return r.sending.length > 0 || r.pend.length > 0 || r.asking || r.asked; }
  function schedOn(r) { return r.switching.all ? r.switching.all.on : r.sched.on; }
  function entryOn(r, en) { return r.switching[en.id] ? r.switching[en.id].on : en.on; }
  function now() { return S.clock ? S.clock.t + (Date.now() - S.clock.at) / 1000 : null; }     /* the time of the service, in seconds */

  /* ---------- texts ---------- */
  function describe(c) {
    return c.map(function (x) {
      if (x.k === 'mode') return tr('m_' + x.v);
      if (x.k === 'temp') return deg(x.v);
      if (x.k === 'frost') return tr('frostBtn');
      if (x.k === 'fan') return tr('fan') + ' ' + tr('f_' + x.v).toLowerCase();
      if (x.k === 'flap') return tr('flap') + ' ' + flapLabel(x.v).toLowerCase();
      return '';
    }).join(' · ');
  }
  function actionOf(en) {
    var c = [];
    if (en.mode) c.push({ k: 'mode', v: en.mode });
    if (en.target != null) c.push({ k: 'temp', v: en.target });
    return c;
  }
  function daysText(d) {
    var s = d.slice().sort().join('');
    if (s === '0123456') return tr('everyDay');
    if (s === '01234') return tr('weekdays');
    if (s === '56') return tr('weekend');
    return d.slice().sort().map(function (i) { return tr('d')[i]; }).join(' ');
  }
  /* Every time that the page shows was computed by the service, in the time zone of the house: date, hm (hour and minute)
     and dow (day of the week, 0 is Monday). The clock of the phone is used only to count the seconds since the last line. */
  function nextText(r) {
    var n = r.sched.next, c = S.clock;
    if (!n || !schedOn(r)) return tr('none');
    var day = tr('d')[n.dow];
    if (c && n.date === c.date) day = tr('today');
    else if (c && n.dow === (c.dow + 1) % 7 && n.t - c.t < 2 * 86400) day = tr('tomorrow');
    return day + ' ' + n.hm + ' · ' + describe(n.c);
  }
  function ageText(r) {
    var t = now();
    if (r.last == null || t == null) return '–';
    var m = Math.max(0, Math.round((t - r.last) / 60));
    if (m < 1) return tr('justNow');
    if (m < 120) return tr('ago').replace('{n}', m);
    if (m < 2880) return tr('agoH').replace('{n}', Math.round(m / 60));
    return tr('agoD').replace('{n}', Math.round(m / 1440));
  }
  function whenText(h) {
    if (S.clock && h.date === S.clock.date) return h.hm;
    var p = String(h.date).split('-');
    return (S.lang === 'no' ? p[2] + '.' + p[1] + '.' : p[2] + '/' + p[1]) + ' ' + h.hm;
  }
  function span(minutes) { return minutes % 60 === 0 ? (minutes / 60) + ' ' + tr('h') : minutes + ' min'; }
  /* A line of the history. The service writes: t and its date and hm; src (page, schedule, elsewhere, unit, service);
     c, the settings, as [{ k, v }]; res, why they were not applied (noconf, notarget, late, frost) or "already";
     at, the times of the schedule entries; late, when they were handled after their time; lim, the minutes that an entry may wait;
     n, a count of entries in place of c; ev, an event in place of all this (lost, back, started). */
  function historyRow(h) {
    if (h.ev) return { when: whenText(h), src: '', text: tr('ev_' + h.ev), cls: h.ev === 'lost' ? 'is-warn' : (h.ev === 'back' ? 'is-ok' : '') };
    var text = h.n ? tr('nEntries').replace('{n}', h.n) : describe(h.c || []);
    if (h.at && !h.n && (h.late || h.res === 'late' || h.at.length > 1)) text = h.at.join(' + ') + ' · ' + text;
    if (h.res === 'already') text += ' — ' + tr('r_already');
    else if (h.res) text += ' — ' + tr('notAppliedFor').replace('{c}', h.res === 'late' ? tr('r_late').replace('{d}', span(h.lim)) : tr('r_' + h.res));
    return { when: whenText(h), src: tr(h.late ? 'src_late' : 'src_' + h.src), text: text, cls: h.res && h.res !== 'already' ? 'is-warn' : '' };
  }
  function errorText(code) {
    if (!code) return '';
    return T[S.lang]['e_' + code] === undefined ? tr('e_other') : tr('e_' + code);
  }
  /* Whether the clock of the phone and the clock of the service show times of day more than 2 minutes apart:
     one of them is wrong, or the phone is in another time zone than the house. The page then shows the time of the service. */
  function clockApart() {
    if (!S.clock) return false;
    var p = S.clock.hm.split(':'), mine = new Date(S.clock.at), d = Math.abs(mine.getHours() * 60 + mine.getMinutes() - p[0] * 60 - p[1]);
    return Math.min(d, 1440 - d) > 2;
  }

  /* ---------- values and lists offered to the themes ---------- */
  function values(r, e) {
    var ed = S.edit, w = r.sched.waiting;
    return {
      local: num(e.local), setpoint: num(setpoint(e)), fan: e.fan == null ? '–' : tr('f_' + e.fan), flap: e.flap == null ? '–' : flapLabel(e.flap),
      next: nextText(r), lateText: w ? w.at.join(' + ') + ' · ' + describe(w.c) : '',
      lqi: r.lqi == null ? '–' : String(r.lqi), age: ageText(r), lastMsg: r.last == null ? tr('lastNone') : tr('lastMsg') + ' ' + ageText(r),
      themeName: tr('th_' + S.theme), serverTime: S.clock ? S.clock.hm : '',
      editTitle: ed && ed.id == null ? tr('newEntry') : tr('editEntry'), editTemp: ed ? num(ed.temp) : '–',
      editError: errorText(S.editError), schedError: errorText(S.schedError)
    };
  }
  function lists(r) {
    return {
      units: S.order.map(function (a) { var x = rec(a); return { addr: a, name: x.name || a, warn: x.marked ? 'is-warn' : '' }; }),
      schedules: r.sched.entries.map(function (en) {
        var on = entryOn(r, en);
        return { id: en.id, time: en.time, days: daysText(en.days), what: describe(actionOf(en)), on: on ? 'is-on' : 'is-off', checked: on ? 'checked' : '' };
      }),
      history: r.hist.map(historyRow),
      editdays: [0, 1, 2, 3, 4, 5, 6].map(function (d) { return { d: d, initial: tr('d1')[d] }; }),
      themes: THEMES.map(function (t) { return { id: t.id, name: tr('th_' + t.id), bg: t.sw[0], fg: t.sw[1], acc: t.sw[2] }; })
    };
  }

  /* ---------- the requests to the service ---------- */
  /* Sends 1 request. Gives { ok, status, data }, data being the JSON of the answer; fails when no answer came. */
  function call(method, path, body) {
    var stop = new AbortController(), timer = setTimeout(function () { stop.abort(); }, ANSWER);
    var options = { method: method, cache: 'no-store', signal: stop.signal };
    if (body !== undefined) { options.headers = { 'Content-Type': 'application/json' }; options.body = JSON.stringify(body); }
    return fetch(path, options).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { /* not an answer of the service */ }
        return { ok: res.ok, status: res.status, data: data };
      });
    }).finally(function () { clearTimeout(timer); });
  }
  function unitPath(r, rest) { return 'api/units/' + encodeURIComponent(r.addr) + '/' + rest; }
  /* A request got no answer: the page says so at once, and connects again. */
  function lost() { S.noServer = true; tried = 0; }

  /* A button press. The page shows the new value at once, with the word "sending", and the service says what the unit made of it.
     pause: the press is sent only when that many milliseconds pass without another press on the same setting. */
  function press(r, setting, value, pause) {
    unpend(r, function (p) { return p.setting === setting; });        /* the last press wins */
    /* the service gets the presses in the order in which they were made: a press on − or + that still waits leaves first */
    if (!pause) r.pend.forEach(function (w) { if (w.timer !== null) { clearTimeout(w.timer); w.timer = null; post(r, w); } });
    var p = { id: ++serial, setting: setting, value: value, timer: null };
    r.pend.push(p);
    if (pause) p.timer = setTimeout(function () { p.timer = null; post(r, p); }, pause); else post(r, p);
  }
  function unpend(r, which) {
    r.pend = r.pend.filter(function (p) {
      if (!which(p)) return true;
      clearTimeout(p.timer);
      return false;
    });
  }
  /* The requests of the presses of a unit leave one after the other: 2 requests that travel together can arrive in the other order. */
  function post(r, p) {
    function mine(x) { return x.id === p.id; }
    function send() {
      if (!r.pend.some(mine)) return null;         /* a later press on the same setting replaced this one */
      if (blocked(r)) { unpend(r, mine); return null; }
      return call('POST', unitPath(r, 'set'), { setting: p.setting, value: p.value }).then(function (a) {
        unpend(r, mine);
        if (a.ok && a.data) gotUnit(a.data);       /* else the service refused the press: the page shows the value of the unit again */
      }, function () { unpend(r, mine); lost(); });
    }
    r.queue = r.queue.then(send).then(later, later);
  }
  /* A change of the schedule. done(code) gets null when the service made it, else why not: the code of its refusal,
     or 'lost' when no answer came (the page then already says that it has no connection). */
  function change(r, method, rest, body, done) {
    call(method, unitPath(r, rest), body).then(function (a) {
      if (a.ok && a.data) gotSched(a.data);
      done(a.ok ? null : (a.data && a.data.error) || 'other');
    }, function () { lost(); done('lost'); }).then(later);
  }
  /* A switch of the schedule shows its new position at once; the answer of the service then says where it is. */
  function flip(r, key, on, rest) {
    var mine = r.switching[key] = { on: on };
    S.schedError = null;
    change(r, 'PUT', rest, { on: on }, function (code) {
      if (r.switching[key] === mine) delete r.switching[key];
      if (code && code !== 'lost') S.schedError = code;
    });
  }
  /* The editor closes when the service made the change; when it refused, the editor stays and says why. */
  function edited(ed, method, rest, body) {
    ed.busy = true; S.editError = null;
    change(R(), method, rest, body, function (code) {
      ed.busy = false;
      if (S.edit !== ed) return;
      if (!code) S.edit = null; else if (code !== 'lost') S.editError = code;
    });
  }

  /* ---------- actions ---------- */
  function editValid() {
    var ed = S.edit;
    return !!ed && /^([01]\d|2[0-3]):[0-5]\d$/.test(ed.time) && ed.days.length > 0 && (ed.mode !== 'keep' || ed.temp != null);
  }
  /* The modes off and fan only have no target; a unit that cools or dries takes no target under 18. */
  function editNoTarget(ed) { return ed.mode === 'off' || ed.mode === 'fan_only'; }
  function editBounded(ed, v) { return bounded(targetKey(ed.mode) || 'heat', v); }

  var A = {
    unit: function (a) {
      if (!S.units[a] || a === S.sel) return;
      S.sel = a; S.edit = null; S.editError = S.schedError = null;
      try { sessionStorage.setItem('heatpump_unit', a); } catch (e) { /* the choice holds until the page is loaded again */ }
    },
    view: function (a) { S.view = a; },
    lang: function (a) { if (known(a) && a !== S.lang) { S.lang = a; remember('lang', a); inAddress('lang', a); } },
    theme: function (a) {
      if (!themeOf(a) || a === S.theme) return;
      /* the chooser must stay under the finger although everything above it changes height: remember where it is, render() puts it back */
      var el = document.getElementById('prefs');
      anchor = el ? { el: el, top: el.getBoundingClientRect().top } : null;
      S.theme = a;
      remember('theme', a);
      inAddress('theme', a);
      paint(a);
      mount(a);
    },
    mode: function (a) {
      var r = R(), e = eff(r);
      if (!has(MODES, a) || (e.mode === a && !e.frost)) return;
      press(r, 'mode', a);
    },
    temp: function (a) {
      var r = R(), e = eff(r);
      if (!editable(r, e)) return;
      var k = targetKey(e.mode), v = bounded(k, e[k] + (a === '+' ? 0.5 : -0.5));
      if (v !== e[k]) press(r, 'target', v, PRESS_PAUSE);
    },
    frost: function () { var r = R(); press(r, 'frost', !eff(r).frost); },
    fan: function (a) {
      var r = R(), e = eff(r);
      if (a === 'next') a = FANS[(FANS.indexOf(e.fan) + 1) % FANS.length];
      if (has(FANS, a) && e.fan !== a) press(r, 'fan', a);
    },
    flap: function (a) {
      var r = R(), e = eff(r);
      if (a === 'next') a = FLAPS[(FLAPS.indexOf(e.flap) + 1) % FLAPS.length];
      if (has(FLAPS, a) && e.flap !== a) press(r, 'flap', a);
    },
    /* "Ask now", in the alert of a unit that does not answer */
    retry: function () {
      var r = R();
      r.asked = true;
      call('POST', unitPath(r, 'ask')).then(function (a) { if (a.ok && a.data) gotUnit(a.data); }, lost)
        .then(function () { r.asked = false; later(); });
    },
    'sched-master': function () { var r = R(); flip(r, 'all', !schedOn(r), 'schedule'); },
    'sched-toggle': function (a) {
      var r = R();
      r.sched.entries.forEach(function (en) { if (en.id === +a) flip(r, en.id, !entryOn(r, en), 'entries/' + en.id); });
    },
    'sched-add': function () { S.edit = { id: null, time: '07:00', days: [0, 1, 2, 3, 4, 5, 6], mode: 'heat', temp: 20, busy: false }; S.editError = null; focusEditor(); },
    'sched-edit': function (a) {
      R().sched.entries.forEach(function (en) {
        if (en.id === +a) S.edit = { id: en.id, time: en.time, days: en.days.slice(), mode: en.mode || 'keep', temp: en.target, busy: false };
      });
      S.editError = null;
      focusEditor();
    },
    'sched-save': function () {
      var ed = S.edit;
      var entry = { time: ed.time, days: ed.days.slice().sort(), mode: ed.mode === 'keep' ? null : ed.mode, target: ed.temp };
      if (ed.id == null) edited(ed, 'POST', 'entries', entry); else edited(ed, 'PUT', 'entries/' + ed.id, entry);
    },
    'sched-cancel': function () { S.edit = null; S.editError = null; },
    'sched-del': function () { var ed = S.edit; if (ed.id != null) edited(ed, 'DELETE', 'entries/' + ed.id); },
    'edit-day': function (a) {
      if (!S.edit) return;
      var d = +a, i = S.edit.days.indexOf(d);
      if (i < 0) S.edit.days.push(d); else if (S.edit.days.length > 1) S.edit.days.splice(i, 1);
    },
    'edit-mode': function (a) {
      var ed = S.edit;
      if (!ed || (a !== 'keep' && !has(MODES, a))) return;
      ed.mode = a;
      if (editNoTarget(ed)) ed.temp = null; else if (ed.temp != null) ed.temp = editBounded(ed, ed.temp);
    },
    'edit-temp-on': function () { var ed = S.edit; if (ed && !editNoTarget(ed)) ed.temp = ed.temp == null ? editBounded(ed, 20) : null; },
    'edit-temp': function (a) { var ed = S.edit; if (ed && ed.temp != null) ed.temp = editBounded(ed, ed.temp + (a === '+' ? 0.5 : -0.5)); }
  };
  function isActive(n, a, r, e) {
    var ed = S.edit;
    switch (n) {
      case 'unit': return S.sel === a;
      case 'view': return S.view === a;
      case 'lang': return S.lang === a;
      case 'theme': return S.theme === a;
      case 'mode': return e.mode === a && !e.frost;
      case 'frost': return e.frost;
      case 'fan': return e.fan === a;
      case 'flap': return e.flap === a;
      case 'sched-master': return schedOn(r);
      case 'sched-toggle': return r.sched.entries.some(function (en) { return en.id === +a && entryOn(r, en); });
      case 'edit-day': return !!ed && has(ed.days, +a);
      case 'edit-mode': return !!ed && ed.mode === a;
      case 'edit-temp-on': return !!ed && ed.temp != null;
    }
    return false;
  }
  function isDisabled(n, a, r, e) {
    var ed = S.edit;
    /* without the service, only what lives in the page still works: choosing the unit, the view, the language, the theme, closing the editor */
    if (S.noServer) return !has(['unit', 'view', 'lang', 'theme', 'sched-cancel'], n);
    if (has(['view', 'lang', 'theme', 'unit'], n)) return false;
    if (!r.addr) return true;                                       /* the service names no unit */
    if (has(['mode', 'frost', 'fan', 'flap'], n)) return blocked(r);
    if (n === 'temp') return !editable(r, e);
    if (n === 'retry') return S.link === 'down' || !r.present || r.asking || r.asked;
    if ((n === 'sched-edit' || n === 'sched-add') && ed && ed.busy) return true;      /* the answer about the entry in the editor is still to come */
    if (n === 'sched-cancel') return false;
    if (n.indexOf('edit-') === 0 || n === 'sched-save' || n === 'sched-del') {
      if (!ed || ed.busy) return true;
      if (n === 'sched-save') return !editValid();
      if (n === 'edit-temp') return ed.temp == null;
      if (n === 'edit-temp-on') return editNoTarget(ed);
    }
    return false;
  }
  function cond(c, r, e) {
    var neg = c.charAt(0) === '!';
    if (neg) c = c.slice(1);
    var p = c.split(':'), res = false;
    switch (p[0]) {
      case 'noserver': res = S.noServer; break;
      case 'offline': res = offline(); break;
      case 'nounits': res = !S.noServer && S.link !== null && S.order.length === 0; break;
      case 'noanswer': res = r.marked; break;
      case 'pending': res = pending(r); break;
      case 'auto': res = e.mode === 'auto'; break;
      case 'late': res = !!r.sched.waiting; break;
      case 'clock-apart': res = clockApart(); break;
      case 'sched-error': res = !!S.schedError; break;
      case 'editing': res = !!S.edit; break;
      case 'edit-existing': res = !!S.edit && S.edit.id != null; break;
      case 'edit-temp': res = !!S.edit && S.edit.temp != null; break;
      case 'edit-error': res = !!S.editError; break;
      case 'view': res = S.view === p[1]; break;
    }
    return neg ? !res : res;
  }
  function focusEditor() {
    setTimeout(function () {
      var el = document.querySelector('[data-editor]');
      if (el && el.scrollIntoView) el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }, 30);
  }

  /* ---------- rendering ---------- */
  function each(sel, fn) { Array.prototype.forEach.call(document.querySelectorAll(sel), fn); }
  function put(el, text) { if (el.textContent !== text) el.textContent = text; }
  function render() {
    clearTimeout(drawing); drawing = null;
    var r = R(), e = eff(r), v = values(r, e), L = lists(r), b = document.body;
    document.documentElement.lang = S.lang === 'no' ? 'nb' : S.lang;
    var cls = ['mode-' + (e.frost ? 'frost' : (e.mode || 'unknown')), 'view-' + S.view, 'lang-' + S.lang];
    if (e.frost) cls.push('is-frost');
    if (offline()) cls.push('is-offline');
    if (S.noServer) cls.push('is-noserver');
    if (r.marked) cls.push('is-noanswer');
    if (blocked(r)) cls.push('is-stale');         /* the values shown are the last ones received, not the current ones */
    if (pending(r)) cls.push('is-pending');
    if (S.edit) cls.push('is-editing');
    if (!editable(r, e)) cls.push('sp-off');
    if (b.className !== cls.join(' ')) b.className = cls.join(' ');

    each('template[data-each]', function (tpl) {
      var name = tpl.getAttribute('data-each'), parent = tpl.parentNode;
      var html = (L[name] || []).map(function (it) {
        return tpl.innerHTML.replace(/\{\{(\w+)\}\}/g, function (m, k) { return it[k] === undefined ? '' : esc(it[k]); });
      }).join('');
      if (tpl.shown === html) return;       /* the same elements stay in the page: a finger that is down on one of them keeps its press */
      tpl.shown = html;
      Array.prototype.slice.call(parent.children).forEach(function (c) { if (c.getAttribute('data-gen') === name) parent.removeChild(c); });
      var tmp = document.createElement('template');
      tmp.innerHTML = html;
      Array.prototype.forEach.call(tmp.content.children, function (c) { c.setAttribute('data-gen', name); });
      parent.insertBefore(tmp.content, tpl);
    });
    each('[data-i18n]', function (el) { put(el, tr(el.getAttribute('data-i18n'))); });
    each('[data-text]', function (el) { var k = el.getAttribute('data-text'); put(el, v[k] === undefined ? '' : v[k]); });
    each('[data-show]', function (el) { el.hidden = !cond(el.getAttribute('data-show'), r, e); });
    each('[data-action]', function (el) {
      var p = el.getAttribute('data-action').split(':'), on = !!isActive(p[0], p[1], r, e), dis = isDisabled(p[0], p[1], r, e);
      el.classList.toggle('is-active', on);
      el.classList.toggle('is-disabled', dis);
      if (el.type === 'checkbox' || el.type === 'radio') el.checked = on;
      if ('disabled' in el) el.disabled = dis;
    });
    each('[data-edit="time"]', function (el) {
      el.disabled = S.noServer || !S.edit || S.edit.busy;
      if (S.edit && el !== document.activeElement && el.value !== S.edit.time) el.value = S.edit.time;
    });
    if (themeHooks[S.theme]) themeHooks[S.theme](e);
    if (anchor) { window.scrollBy(0, anchor.el.getBoundingClientRect().top - anchor.top); anchor = null; }
  }
  /* Draws the page once, after the lines of the service that came together. */
  function later() { if (drawing === null) drawing = setTimeout(render, 0); }

  /* ---------- events ---------- */
  /* A touch outside an open menu folds it. pointerdown says it too: Safari on iPhone sends no click for a touch on what
     is not a control ("If the user taps a nonclickable element, no events are generated", Apple, Safari Web Content Guide). */
  function foldMenus(ev) { each('details[data-autoclose][open]', function (d) { if (!d.contains(ev.target)) d.open = false; }); }
  document.addEventListener('pointerdown', foldMenus);
  document.addEventListener('click', function (ev) {
    foldMenus(ev);
    var el = ev.target.closest ? ev.target.closest('[data-action]') : null;
    if (!el || el.disabled || el.classList.contains('is-disabled')) return;
    if (el.tagName === 'A') ev.preventDefault();
    /* the page may have changed since it was last drawn: whether the control is locked is looked at again */
    var p = el.getAttribute('data-action').split(':'), r = R();
    if (A[p[0]] && !isDisabled(p[0], p[1], r, eff(r))) { A[p[0]](p[1]); render(); }
    var menu = el.closest('details[data-autoclose]');
    if (menu) menu.open = false;
  });
  document.addEventListener('input', function (ev) {
    var el = ev.target;
    if (!S.edit || !el.getAttribute || el.getAttribute('data-edit') !== 'time') return;
    S.edit.time = el.value;
    render();
  });

  /* ---------- the connection to the service ---------- */
  /* The page keeps 1 connection open (GET events). On it the service writes 1 line per change, and at least 1 line
     every 10 seconds. Each line has a name:
       hello   { build, tick }           first line of a connection: the version of the page that the service holds,
                                         and the seconds between 2 lines when nothing changes
       tick    { t, date, hm, dow }      the time of the service
       hub     { link, order }           whether the service reaches Zigbee2MQTT, and the addresses of the units
       unit    { addr, name, rev, ... }  the values of 1 unit, and the button presses that the service is sending to it
       sched   { addr, rev, on, entries, next, waiting }     the schedule of 1 unit
       hist    { addr, items }           the history of 1 unit
     rev grows with each change, also through a restart of the service: an answer that is older than what the page
     already shows is ignored. */
  var source = null, heard = Date.now(), everHeard = false, tried = 0;
  var silence = 25000;        /* QUIET times the delay that the service gives in its first line: 10 seconds */

  function connect() {
    if (source) source.close();
    tried = Date.now();
    var es = source = new EventSource('events');
    function on(name, got) {
      es.addEventListener(name, function (ev) {
        var data;
        if (es !== source) return;
        try { data = JSON.parse(ev.data); } catch (e) { return; }
        heard = Date.now(); everHeard = true; S.noServer = false;
        got(data);
        later();
      });
    }
    on('hello', gotHello); on('tick', gotTick); on('hub', gotHub); on('unit', gotUnit); on('sched', gotSched); on('hist', gotHist);
    /* a browser tries again by itself after some failures and not after others: watch() does it in every case */
    es.onerror = function () { if (es === source) { es.close(); source = null; } };
  }
  function disconnect() { if (source) { source.close(); source = null; } }
  /* Runs every second. */
  function watch() {
    if (document.hidden) return;
    var t = Date.now();
    if (!S.noServer && t - heard > (everHeard ? silence : FIRST_LINE)) { S.noServer = true; later(); }
    if ((S.noServer || !source) && t - tried >= RETRY) connect();
  }
  /* A page that nobody looks at closes its connection: the service then asks the units less often.
     A page that is looked at again connects at once, as a page that starts. */
  function seen() {
    if (document.hidden) { disconnect(); return; }
    heard = Date.now(); everHeard = false;
    connect();
  }

  function gotHello(m) {
    /* the service now sends everything again; when it restarted, its counters started again too */
    Object.keys(S.units).forEach(function (a) { S.units[a].rev = -1; S.units[a].sched.rev = -1; });
    if (m.tick > 0) silence = QUIET * m.tick * 1000;
    var mine = document.querySelector('meta[name="build"]');
    if (!mine || !m.build || m.build === mine.getAttribute('content')) return;
    /* the service holds a newer version of the page than this one: load it, once per version */
    try {
      if (sessionStorage.getItem('heatpump_build') === m.build) return;
      sessionStorage.setItem('heatpump_build', m.build);
      location.reload();
    } catch (e) { /* a browser without this storage keeps the page that it has */ }
  }
  function gotTick(m) { S.clock = { t: m.t, date: m.date, hm: m.hm, dow: m.dow, at: Date.now() }; }
  function gotHub(m) {
    S.link = m.link === 'ok' ? 'ok' : 'down';
    S.order = m.order;
    S.order.forEach(rec);
    Object.keys(S.units).forEach(function (a) { if (!has(S.order, a)) delete S.units[a]; });
    if (has(S.order, S.sel)) return;
    var before = null;
    try { before = sessionStorage.getItem('heatpump_unit'); } catch (e) { /* no storage: the first unit */ }
    S.sel = has(S.order, before) ? before : (S.order[0] || null);
    S.edit = null; S.editError = S.schedError = null;
  }
  function gotUnit(m) {
    var r = rec(m.addr);
    if (m.rev < r.rev) return;
    ['name', 'rev', 'present', 'mode', 'frost', 'heat', 'cool', 'local', 'fan', 'flap', 'kept', 'lqi', 'last', 'marked', 'asking', 'sending']
      .forEach(function (k) { r[k] = m[k]; });
  }
  function gotSched(m) {
    var r = rec(m.addr);
    if (m.rev < r.sched.rev) return;
    r.sched = m;
    /* the entry in the editor was deleted from another page */
    if (S.edit && S.edit.id != null && m.addr === S.sel && !m.entries.some(function (en) { return en.id === S.edit.id; })) { S.edit = null; S.editError = null; }
  }
  function gotHist(m) { rec(m.addr).hist = m.items; }


  /* Icons for the themes: <svg class="ic"><use href="#i-heat"></use></svg> */
  var ICONS = {
    off: '<path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/>',
    heat: '<circle cx="12" cy="12" r="4.5"/><line x1="12" y1="1.5" x2="12" y2="4"/><line x1="12" y1="20" x2="12" y2="22.5"/><line x1="4.6" y1="4.6" x2="6.3" y2="6.3"/><line x1="17.7" y1="17.7" x2="19.4" y2="19.4"/><line x1="1.5" y1="12" x2="4" y2="12"/><line x1="20" y1="12" x2="22.5" y2="12"/><line x1="4.6" y1="19.4" x2="6.3" y2="17.7"/><line x1="17.7" y1="6.3" x2="19.4" y2="4.6"/>',
    cool: '<line x1="12" y1="2" x2="12" y2="22"/><line x1="3.34" y1="7" x2="20.66" y2="17"/><line x1="3.34" y1="17" x2="20.66" y2="7"/><polyline points="9.5 3.5 12 6 14.5 3.5"/><polyline points="9.5 20.5 12 18 14.5 20.5"/>',
    dry: '<path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/>',
    fan_only: '<path d="M9.59 4.59A2 2 0 1 1 11 8H2m10.59 11.41A2 2 0 1 0 14 16H2m15.73-8.27A2.5 2.5 0 1 1 19.5 12H2"/>',
    auto: '<circle cx="12" cy="12" r="9.5"/><path d="M8.5 16.5l3.5-9 3.5 9M9.8 13.4h4.4"/>',
    frost: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    plus: '<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>',
    minus: '<line x1="5" y1="12" x2="19" y2="12"/>',
    clock: '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    globe: '<circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>',
    chev: '<polyline points="6 9 12 15 18 9"/>',
    alert: '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>',
    wifi: '<path d="M5 12.55a11 11 0 0 1 14.08 0"/><path d="M1.42 9a16 16 0 0 1 21.16 0"/><path d="M8.53 16.11a6 6 0 0 1 6.95 0"/><line x1="12" y1="20" x2="12.01" y2="20"/>',
    moon: '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>',
    list: '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>',
    sliders: '<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>',
    thermo: '<path d="M14 14.76V3.5a2.5 2.5 0 0 0-5 0v11.26a4.5 4.5 0 1 0 5 0z"/>',
    flap1: '<line x1="2" y1="3.5" x2="22" y2="3.5"/><line x1="5.0" y1="8.0" x2="18.9" y2="9.9"/><polyline points="14.8 7.0 18.9 9.9 14.2 11.7"/>',
    flap2: '<line x1="2" y1="3.5" x2="22" y2="3.5"/><line x1="5.0" y1="8.0" x2="17.1" y2="15.0"/><polyline points="14.5 10.8 17.1 15.0 12.1 14.8"/>',
    flap3: '<line x1="2" y1="3.5" x2="22" y2="3.5"/><line x1="5.0" y1="8.0" x2="13.6" y2="19.0"/><polyline points="12.8 14.1 13.6 19.0 9.1 17.0"/>',
    flap4: '<line x1="2" y1="3.5" x2="22" y2="3.5"/><line x1="5.0" y1="8.0" x2="8.9" y2="21.5"/><polyline points="9.9 16.6 8.9 21.5 5.4 17.9"/>',
    swing: '<line x1="2" y1="3.5" x2="22" y2="3.5"/><path d="M18.0 8.9A13 13 0 0 1 7.7 20.7"/><polyline points="15.6 12.7 18.0 8.9 19.8 13.0"/><polyline points="12.0 22.0 7.7 20.7 11.2 17.8"/>'
  };
  function sprite() {
    var h = '<svg xmlns="http://www.w3.org/2000/svg" style="position:absolute;width:0;height:0;overflow:hidden" aria-hidden="true">';
    Object.keys(ICONS).forEach(function (k) { h += '<symbol id="i-' + k + '" viewBox="0 0 24 24">' + ICONS[k] + '</symbol>'; });
    document.body.insertAdjacentHTML('afterbegin', h + '</svg>');
  }

  /* ---------- start ---------- */
  function start() {
    S.lang = pickLang();
    mount(S.theme);
    sprite();
    render();
    /* The theme chooser is the last line of the page: when it unfolds, what it holds appears under the screen. Bring it into view. */
    var chooser = document.getElementById('prefs');
    if (chooser) chooser.addEventListener('toggle', function () { if (chooser.open) chooser.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); });
    document.addEventListener('visibilitychange', seen);
    window.addEventListener('pagehide', disconnect);
    window.addEventListener('pageshow', function (ev) { if (ev.persisted) seen(); });      /* the browser shows the page again without loading it */
    seen();
    setInterval(watch, 1000);
  }
  /* What a theme uses: App.theme('id', fn) gives the function that draws what the theme draws by code. It is called
     at each change with the values of the unit that the page shows: mode, frost, heat, cool, local, fan, flap.
     App.setpoint(values) is the target that the page shows for them, or null when there is none. */
  window.App = { theme: function (id, fn) { themeHooks[id] = fn; }, setpoint: setpoint };
  S.theme = pickTheme();
  paint(S.theme);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();

// The page asks for the incident every two seconds, and almost every answer is
// identical to what is already on screen - an investigation does something new
// every few seconds at best. So the fragment carries a version of what it says,
// and a reply that says the same thing is not applied at all: the page does not
// move unless the incident does.
//
// One that says something new changes only what differs. An element in both
// stays the element it was, with how far across it was scrolled, the keyboard
// on it and the words selected in it. Replaced, it would be a new one that has
// none of them, every few seconds and under whoever is reading.
//
// Listeners go on `document` rather than `document.body`, because this runs in
// the head where there is not a body yet - and a listener added to `null` is
// the failure that made the two-second jump look unfixable.
(function () {
  // `hx-swap="morph:outerHTML"`, which each polled part asks for. Here rather
  // than idiomorph's own extension for htmx, which its makers have deprecated.
  htmx.defineExtension('morph', {
    handleSwap: function (style, target, arrived) {
      return style === 'morph:outerHTML' &&
             Idiomorph.morph(target, arrived.children, {
               morphStyle: 'outerHTML',
               callbacks: {beforeNodeMorphed: mayChange},
             });
    },
  });

  // What carries `data-kept` is left alone, and all that is in it, while the
  // answer carries the same: a note half typed, a button switched off while it
  // is answered, a table with the same rows.
  function mayChange(shown, arriving) {
    var kept = shown.dataset && shown.dataset.kept;

    return kept === undefined || kept !== arriving.dataset.kept;
  }

  // Whether the reader was following the newest row of each table, by its name.
  var followed = {};
  var focused = null;

  function frames(fn) {
    document.querySelectorAll('[data-scroll]').forEach(fn);
  }

  // Argus's clock: where it stood in the last answer, how many of its seconds
  // pass in one of the reader's, and when that was heard. Every time on the page
  // is Argus's, and a stack may run its clock faster than the reader's.
  var clock = {stood: Date.now(), speed: 1, heard: performance.now()};

  function setTheClock(stood, speed) {
    clock = {stood: Date.parse(stood), speed: Number(speed), heard: performance.now()};
  }

  function now() {
    return clock.stood + (performance.now() - clock.heard) * clock.speed;
  }

  // Ahead of everything below that counts from it as the page opens.
  document.addEventListener('DOMContentLoaded', function () {
    var polled = document.querySelector('[data-now]');

    if (polled) { setTheClock(polled.dataset.now, polled.dataset.speed); }

    answeredAt = now();
  });

  document.addEventListener('htmx:beforeSwap', function (event) {
    var target = event.detail.target;
    var said = event.detail.serverResponse || '';
    var arriving = theVersionIn(said);
    var toldTheTime = /data-now="([^"]*)"\s+data-speed="([^"]*)"/.exec(said);

    // From every answer, one that is not swapped in included: most are not.
    if (toldTheTime) { setTheClock(toldTheTime[1], toldTheTime[2]); }

    // Not Argus's: a sign-in page of whatever stands in front of it, say. Swapped
    // in, it would take the incident off the page, and the asking with it.
    if (event.detail.requestConfig.verb === 'get' && arriving === null) {
      event.detail.shouldSwap = false;
      return;
    }

    if (target && arriving !== null && target.getAttribute('data-version') === arriving) {
      event.detail.shouldSwap = false;
      return;
    }

    // A real change, so a table may be about to grow: remember of each whether
    // its reader was following the end of it.
    // Keyed by name rather than by position, because the evidence tables
    // appear as the first metrics and the first logs arrive, and an index
    // would take the logs for the metrics.
    frames(function (frame) { followed[frame.dataset.scroll] = atTheEnd(frame); });

    focused = document.activeElement;
  });

  document.addEventListener('htmx:afterSwap', function () {
    // A different incident is a different page: the tables are somebody else's
    // now, and putting the reader back where they were in the last one leaves
    // them halfway down an unrelated story. So the view starts over.
    // What the redraw kept is taken back too: how far across a table was, and
    // the keyboard, on a link that now leads into the other incident.
    if (theIncidentChanged()) {
      followed = {};
      frames(function (frame) { frame.scrollLeft = 0; });
      window.scrollTo(0, 0);
      say('refusal', '');

      if (document.activeElement.closest('[hx-get]')) { theHeading().focus(); }
    }

    frames(restore);
    takeUpTheNotes();
    elapse();
    announceTheStatus();
    nameTheTab();
    dropWhatIsAnswered();
    // A redraw may have taken away what had it.
    giveTheFocusBackTo(focused);
  });

  // Every answer to a poll carries one, so what has none is not Argus's.
  function theVersionIn(said) {
    var version = /data-version="([^"]*)"/.exec(said);

    return version && version[1];
  }

  // htmx drops a failed reply without a word, so a page whose server has died
  // looks like one with nothing new to say: "live", and a clock still running.
  // What went wrong is said in the two lines at the foot of the window.
  //
  // `loadend` on the request itself, because it comes however the request
  // ends. htmx's own event is sent from the element that asked, and never gets
  // here once a redraw has taken that element off the page.
  var answeredAt = now();

  // The control whose press Argus did not confirm, by its id, while the page is
  // saying so.
  var unconfirmed = null;

  document.addEventListener('htmx:beforeRequest', function (event) {
    var reply = event.detail.xhr;

    if (event.detail.requestConfig.verb === 'get') {
      reply.addEventListener('loadend', function () {
        heard(wentThrough(reply) && theVersionIn(reply.responseText) !== null, reply);
      });
      return;
    }

    var pressed = document.activeElement;
    var control = event.detail.elt;
    var about = showing;

    // Emptied as a control is pressed, so the same refusal twice is said twice.
    say('refusal', '');
    unconfirmed = null;

    reply.addEventListener('loadend', function () {
      if (wentThrough(reply) && saysWhatWasPressed(reply)) {
        showWhatItDid(reply, control);
      } else {
        say('refusal', whyNot(reply, about));
        unconfirmed = about === showing && !refusedOutright(reply) ? control.id : null;
        // A poll may have had the answer before the press did.
        dropWhatIsAnswered();
      }

      // A control is switched off while it is being answered, and a browser
      // takes the focus from what is switched off.
      giveTheFocusBackTo(pressed);
    });
  });

  // The press is done, and the page shows it at once rather than at its next
  // poll. The control stays off until the answer takes it away: pressed again it
  // would be refused, which reads as though the first press had failed. Where
  // Argus has the page reload, that shows it.
  function showWhatItDid(reply, control) {
    if (reply.getResponseHeader('HX-Refresh')) { return; }

    control.disabled = true;
    document.querySelectorAll('[hx-get]').forEach(function (polled) {
      htmx.ajax('GET', polled.getAttribute('hx-get'), {source: polled});
    });
  }

  // "Argus did not confirm this" is answered once a redraw has taken the
  // control away: the status beside it says what became of the incident. A
  // refusal is an answer already, and stays.
  function dropWhatIsAnswered() {
    if (unconfirmed === null || document.getElementById(unconfirmed)) { return; }

    say('refusal', '');
    unconfirmed = null;
  }

  // Argus answers a press with the incident it was about. A sign-in page in the
  // way answers with a success too, and has done nothing.
  function saysWhatWasPressed(reply) {
    try {
      return 'incident_id' in JSON.parse(reply.responseText);
    } catch (notArguss) {
      return false;
    }
  }

  // By the status rather than by htmx's `successful`, which it leaves unset on
  // a reply that has the page reload - what "resolved" is answered with.
  function wentThrough(reply) {
    return reply.status >= 200 && reply.status < 300;
  }

  // Unless the reader has moved on to something else meanwhile. To the heading
  // where the control has gone or is switched off: what became of the press is
  // said beside it, and from nowhere the next Tab starts the page over.
  function giveTheFocusBackTo(control) {
    if (!control || document.activeElement !== document.body) { return; }

    var gone = !control.isConnected || control.disabled;

    (gone ? theHeading() : control).focus();
  }

  function theHeading() {
    return document.querySelector('h1');
  }

  function heard(answered, reply) {
    if (answered) { answeredAt = now(); }

    document.documentElement.classList.toggle('stale', !answered);
    say('connection', answered ? '' : whyItIsOutOfDate(reply));
  }

  // Argus answers with a reason where it has nothing to show any more: the
  // incident is not there, or its record cannot be read. Said as no answer at
  // all, it would send somebody looking for a connection that works.
  function whyItIsOutOfDate(reply) {
    var reason = theReasonIn(reply);
    // On Argus's clock, in UTC, as every other time on the page is.
    var since = new Date(answeredAt).toISOString().slice(11, 19) + ' UTC';

    return reason === null
      ? 'This page has not been able to update since ' + since +
        '. What it shows may be out of date.'
      : 'Argus can no longer show this: ' + reason + '. What is shown is from ' + since + '.';
  }

  // Only a 4xx is certainly "not done".
  function refusedOutright(reply) {
    return reply.status >= 400 && reply.status < 500;
  }

  // After a crash or a lost connection the press may have gone through, and the
  // incident's status is what says whether it did - on this page only while it
  // shows that incident and still asks.
  function whyNot(reply, about) {
    if (refusedOutright(reply)) {
      return 'Not done: ' + (theReasonIn(reply) || 'it was refused, with no reason given') + '.';
    }

    if (about !== showing) {
      return 'Argus did not confirm this for incident #' + about.slice(0, 8) +
             '. The page of that incident will say whether it was done.';
    }

    return 'Argus did not confirm this. ' + (document.querySelector('[hx-get]')
      ? 'The status on this page will say whether it was done.'
      : 'Reload the page to see whether it was done.');
  }

  // Only words are a reason: a request the framework refuses as malformed gives
  // a list in their place, and something in front of Argus may give anything.
  // `null` where there is none.
  function theReasonIn(reply) {
    var reason = null;

    try {
      reason = JSON.parse(reply.responseText).detail;
    } catch (notArguss) { /* Not JSON, or JSON with nothing in it to ask. */ }

    return typeof reason === 'string' ? reason : null;
  }

  function say(id, words) {
    write(document.getElementById(id), words);
  }

  // Written only when it changes, or a screen reader repeats it on every poll and
  // words selected in it are lost.
  function write(element, words) {
    if (element.textContent !== words) { element.textContent = words; }
  }

  // Somebody who cannot see the badge is told when it changes, and is told
  // that alone: the timeline read out would be read out whole every time.
  // Nothing is said of the status a page opens with, which is on it to read.
  var announced = null;

  document.addEventListener('DOMContentLoaded', function () { announced = theStatusShown(); });

  function announceTheStatus() {
    var status = theStatusShown();

    if (status === null || status === announced) { return; }

    announced = status;
    say('announcement', status);
  }

  // Somebody in another tab sees nothing of this page but its tab, so that is
  // where they learn that an incident is over. The history has none to name: it
  // is polled too, and is about every incident.
  function nameTheTab() {
    var shown = document.querySelector('[data-tab]');

    if (shown) { document.title = shown.dataset.tab; }
  }

  // With the incident's name, because the front page moves to a newer one.
  function theStatusShown() {
    var badge = document.querySelector('#now .status, #walk .status');

    return badge && theHeading().textContent.trim() + ': ' + badge.textContent;
  }

  // The incident the page is showing, and null on a page that shows none. Only
  // the front page moves from one to another.
  var showing = null;

  // Asked once as the page opens, so the first redraw has one to compare with.
  document.addEventListener('DOMContentLoaded', theIncidentChanged);

  function theIncidentChanged() {
    var shown = document.querySelector('[data-live-incident]');
    var now = shown ? shown.dataset.liveIncident : null;
    var changed = showing !== null && now !== showing;

    showing = now;

    return changed;
  }

  // A note half typed is kept for as long as the tab is, under its incident's id:
  // the front page moves to a newer incident by itself, and the form goes with
  // the older one. Wherever this tab shows that incident again, its note is as it
  // was left.
  var NOTES = '.resolve-note';

  document.addEventListener('input', function (event) {
    if (event.target.matches(NOTES)) { keep(event.target); }
  });

  // One emptied is kept too, or going back to a page the browser kept whole would
  // bring the old words back. What was kept before goes first: where there is no
  // room for the new words, the old ones would replace them on the page.
  function keep(note) {
    try {
      sessionStorage.removeItem(whereItIsKept(note));
      sessionStorage.setItem(whereItIsKept(note), note.value);
    } catch (refused) { /* The browser keeps nothing: the note is on the page alone. */ }
  }

  function takeUpTheNotes() {
    document.querySelectorAll(NOTES).forEach(function (note) {
      var kept = null;

      try {
        kept = sessionStorage.getItem(whereItIsKept(note));
      } catch (refused) { /* Then nothing was kept. */ }

      // Only where it differs, so one being typed is never touched.
      if (kept !== null && note.value !== kept) { note.value = kept; }
    });
  }

  function whereItIsKept(note) {
    return 'what-ended-' + note.form.dataset.resolve;
  }

  document.addEventListener('DOMContentLoaded', takeUpTheNotes);
  // A browser may keep the page it leaves whole, and going back shows it as it was
  // left, with the note as it was then.
  window.addEventListener('pageshow', takeUpTheNotes);

  // How close to the bottom still counts as following the newest row. A few
  // pixels of slack, because a table is rarely scrolled to exactly its last
  // pixel and a reader who meant to be at the end should not be treated as
  // having left it.
  var STILL_AT_THE_END = 40;

  function atTheEnd(frame) {
    return frame.scrollHeight - frame.scrollTop - frame.clientHeight <= STILL_AT_THE_END;
  }

  // A table follows its newest row until the reader looks away from it, and
  // starts following again the moment they scroll back to the end. That is the
  // whole rule, and it is the shop console's rule too: what is happening now
  // is at the bottom, so being at the bottom means wanting to see it - and
  // being anywhere else means reading something, which nothing should
  // interrupt.
  function restore(frame) {
    var name = frame.dataset.scroll;

    if (!(name in followed)) {
      startOver(frame);
    } else if (followed[name]) {
      frame.scrollTop = frame.scrollHeight;
    }
  }

  // Where a table is that nobody has read yet: at its newest row too, but for
  // the story of an incident that is over. Nothing in it is happening now, so
  // it is read from its first line.
  function startOver(frame) {
    frame.scrollTop = frame.dataset.opens === 'at-its-start' ? 0 : frame.scrollHeight;
  }

  // As the page opens, the row its address names comes before either. Looked up
  // by the address and not by `:target`, which matches nothing yet on a page
  // that is being reloaded.
  function open(frame) {
    var linkedTo = document.getElementById(location.hash.slice(1));

    if (frame.contains(linkedTo)) {
      frame.scrollTop = linkedTo.offsetTop - frame.clientHeight / 2;
    } else {
      startOver(frame);
    }
  }

  document.addEventListener('DOMContentLoaded', function () { frames(open); });

  // The elapsed time is a clock, not a fact about the incident, so the browser
  // counts it, on Argus's clock: kept on the server it would change on every
  // poll, every poll would be a change, and nothing above would ever skip a
  // swap. It also reads better - seconds that advance one at a time rather than
  // two at a time.
  function elapse() {
    document.querySelectorAll('.elapsed[data-opened]').forEach(function (shown) {
      var opened = Date.parse(shown.dataset.opened);
      var ended = shown.dataset.finished ? Date.parse(shown.dataset.finished) : now();
      var seconds = Math.max(0, Math.floor((ended - opened) / 1000));

      write(shown, asATimer(seconds));
    });

    document.querySelectorAll('.since[data-since]').forEach(function (shown) {
      write(shown, howLongAgo(now() - Date.parse(shown.dataset.since)));
    });
  }

  // In the shape the page is sent it in: the hours once there is one.
  function asATimer(seconds) {
    var minutes = Math.floor(seconds / 60);
    var hours = Math.floor(minutes / 60);

    return (hours ? hours + ':' + twoDigits(minutes % 60) : minutes) + ':' + twoDigits(seconds % 60);
  }

  function twoDigits(number) {
    return String(number).padStart(2, '0');
  }

  // A run goes on reading as "live" while nothing is working on it: its worker
  // has stopped, or the model cannot be reached. So once a step is later than
  // they usually are, the page says how long ago the last one was.
  var WORTH_SAYING = 30;

  function howLongAgo(milliseconds) {
    var seconds = Math.floor(milliseconds / 1000);

    if (seconds < WORTH_SAYING) { return ''; }

    return 'last step ' + (seconds < 60 ? seconds + ' s'
                                        : Math.floor(seconds / 60) + ' min') + ' ago';
  }

  document.addEventListener('DOMContentLoaded', elapse);
  setInterval(elapse, 1000);

  // Each UTC time in a postmortem, said again on the reader's own clock, on the
  // 24-hour clock the UTC one is written in. Left out where that clock is UTC
  // already, since it would only repeat the line.
  function sayTheLocalTimes() {
    document.querySelectorAll('.local').forEach(function (span) {
      var from = new Date(span.dataset.localFrom || span.dataset.localAt);
      var to = span.dataset.localTo && new Date(span.dataset.localTo);

      if (from.getTimezoneOffset() === 0) { return; }

      // The day is said where it is not the one a reader would take it for: the
      // UTC time's beside it, and for the end of a span, the day it began.
      span.textContent = ' (' + dayUnless(from.getDate() === from.getUTCDate(), from) +
          timeOf(from) +
          (to ? ' to ' + dayUnless(to.getDate() === from.getDate(), to) + timeOf(to) : '') +
          ' local)';
    });
  }

  // Said as the UTC time says a day, whatever the browser's language is.
  function dayUnless(plain, at) {
    return plain ? '' : at.toLocaleDateString('en-US', {month: 'short', day: 'numeric'}) + ', ';
  }

  // To the second only where the moment has one, as the UTC time beside it.
  function timeOf(at) {
    var parts = {hour: '2-digit', minute: '2-digit', hourCycle: 'h23'};

    if (at.getSeconds()) { parts.second = '2-digit'; }

    return at.toLocaleTimeString([], parts);
  }

  document.addEventListener('DOMContentLoaded', sayTheLocalTimes);

  // The masthead shrinks once the page has been scrolled, and comes back at
  // the top. One class, so the sizes stay in the stylesheet with the rest.
  //
  // Two thresholds rather than one: it has to be scrolled well past the point
  // where it shrank before it grows again, so a scroll that hovers around the
  // threshold does not toggle it on every pixel.
  var SHRINK_PAST = 96;
  var GROW_BEFORE = 24;

  function fitTheMasthead() {
    var masthead = document.querySelector('header');

    if (!masthead) return;

    var compact = masthead.classList.contains('compact');

    // One that scrolls away with the page has nothing to make room for.
    if (window.scrollY > SHRINK_PAST) {
      compact = getComputedStyle(masthead).position === 'fixed';
    }
    if (window.scrollY < GROW_BEFORE) { compact = false; }

    masthead.classList.toggle('compact', compact);
    // The line under it - the alert, the status, the elapsed time - sticks
    // directly below, and the masthead changes height when it shrinks. So its
    // height is measured and published rather than written into the
    // stylesheet, where it would be right at one size and wrong at the other.
    document.documentElement.style.setProperty(
      '--masthead', masthead.getBoundingClientRect().height + 'px'
    );

    // The line itself covers what is linked to as much as the masthead does,
    // and it is a different height once it wraps. Not every page has one.
    var line = document.querySelector('.alert');

    document.documentElement.style.setProperty(
      '--header-line', (line ? line.getBoundingClientRect().height : 0) + 'px'
    );
  }

  // A table in a frame has a heading of its own that sticks, as tall as its
  // longest column name wraps to: three lines, for the metrics on a small screen.
  //
  // A redraw takes it off the timeline's table, along with everything else the
  // page was not sent, so it is measured again after each. A table of the
  // evidence loses it only where its rows changed.
  function fitTheHeadings() {
    document.querySelectorAll('.scroll > table').forEach(function (table) {
      table.style.setProperty(
        '--heading', table.querySelector('thead th').getBoundingClientRect().height + 'px'
      );
    });
  }

  // The lines at the foot of the window lie over the page. They are as tall as
  // what they say, and nothing where they say nothing.
  function fitTheNotices() {
    document.documentElement.style.setProperty(
      '--notices', document.querySelector('.notices').getBoundingClientRect().height + 'px'
    );
  }

  // Any of them can change height with no scroll to say so: the masthead over
  // the moments it takes to shrink, the line when words that come and go take it
  // to a second one, a heading as its columns fill, the lines at the foot as
  // something goes wrong and is put right. So they are measured again
  // whenever their height changes, and what a poll has swapped in is new to watch.
  function fitWhatSticks() {
    fitTheMasthead();
    fitTheHeadings();
    fitTheNotices();
  }

  var resized = new ResizeObserver(fitWhatSticks);

  function watchWhatSticks() {
    // At once as well, because a page opened at a row is scrolled to it before
    // the first change of height is reported.
    fitWhatSticks();
    resized.disconnect();
    document.querySelectorAll(
      'header, .alert, .scroll thead th:first-child, .notices'
    ).forEach(function (each) {
      resized.observe(each, {box: 'border-box'});
    });
  }

  // The space the page keeps for the masthead: its *full* height, whatever
  // height it is currently wearing.
  //
  // This is what makes the shrinking work at all. The masthead is out of the
  // flow, and the room left for it never changes - so shrinking it cannot
  // shorten the document. A masthead that shortened the document pulled the
  // scroll position up with it, which took the page back under the threshold,
  // which grew it again: the flicker that looked like the shrinking simply not
  // working. Nothing about thresholds could have fixed that; the page has to
  // stop moving when the masthead does.
  //
  // Measured rather than written down, because the height is a photograph's
  // aspect ratio times a viewport-relative width, and the class is taken off
  // to measure it because it is the full height that is being reserved.
  function reserveTheMasthead() {
    var masthead = document.querySelector('header');

    if (!masthead) return;

    var compact = masthead.classList.contains('compact');

    // No transition while it is measured, or the height read back is whatever
    // the animation happened to be passing through.
    masthead.classList.add('measuring');
    masthead.classList.remove('compact');

    var full = masthead.getBoundingClientRect().height;

    masthead.classList.toggle('compact', compact);
    masthead.getBoundingClientRect();
    masthead.classList.remove('measuring');

    document.documentElement.style.setProperty('--masthead-full', full + 'px');
  }

  function fitAndReserve() {
    reserveTheMasthead();
    fitTheMasthead();
  }

  document.addEventListener('DOMContentLoaded', fitAndReserve);
  // The artwork decides the full height and is not measurable until it has
  // loaded, so the reservation is taken again once it has.
  window.addEventListener('load', fitAndReserve);
  document.addEventListener('DOMContentLoaded', watchWhatSticks);
  document.addEventListener('htmx:afterSwap', watchWhatSticks);
  window.addEventListener('scroll', fitTheMasthead, {passive: true});
  window.addEventListener('resize', fitAndReserve, {passive: true});
})();

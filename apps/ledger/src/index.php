<?php
require __DIR__.'/init_db.php';
require __DIR__.'/layout.php';
db();
ledger_open('Ledgerly · Billing and receivables', 'home');
?>
<section class="hero close-desk" id="content">
  <header class="section-inner close-heading">
    <p class="eyebrow">Billing and receivables</p>
    <h1>The month, in balance.</h1>
  </header>
  <div class="hero-grid close-workspace">
    <div class="close-intake">
      <p class="lede">Ledgerly gives practices one desk to post invoices, collect statements and put a month in front of the partner who signs it.</p>
      <div class="hero-actions">
        <a class="btn btn-primary" href="#sign-in">Sign in</a>
        <a class="btn btn-ghost" href="/search.php">Search the books</a>
      </div>
    </div>
    <article class="close-statement" aria-labelledby="sample-statement">
      <header class="vis-top"><span>November close</span><span>ML-2041</span></header>
      <div class="statement-body">
        <p class="eyebrow">Sample statement</p>
        <h2 class="vis-title" id="sample-statement">Northwind Practice</h2>
        <table class="statement-table" aria-label="November close balances">
          <tbody>
            <tr><th scope="row">Opening cash</th><td>$428,110.00</td></tr>
            <tr><th scope="row">Invoices issued</th><td>86</td></tr>
            <tr><th scope="row">Collected</th><td>$191,440.18</td></tr>
            <tr class="total"><th scope="row">Still open</th><td>$36,820.40</td></tr>
          </tbody>
        </table>
        <p class="vis-foot">Awaiting partner sign-off · Harbour books</p>
      </div>
    </article>
  </div>
  <dl class="section-inner close-metrics">
    <div><dt>Median close, last quarter</dt><dd>11 min</dd></div>
    <div><dt>Entities on one practice desk</dt><dd>48</dd></div>
    <div><dt>Invoices posted this quarter</dt><dd>14,200</dd></div>
  </dl>
</section>

<section class="practice-register" aria-label="Practices on Ledgerly">
  <div class="section-inner">
    <ul class="wordmarks">
      <li>Northwind Practice</li>
      <li>Harbor Counsel</li>
      <li>Field &amp; Moss</li>
      <li>Kite Studio</li>
      <li>Lumen Advisory</li>
    </ul>
  </div>
</section>

<section class="section band" id="product">
  <div class="section-inner ledger-index">
    <header>
      <p class="eyebrow">The practice desk</p>
      <h2>Keep the papers with the decision.</h2>
      <p class="sub">Each invoice keeps its note. Each statement belongs to a month. The close brings both back into view.</p>
    </header>
    <div class="ledger-services">
      <article class="card feature reveal">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
        <div><h3>Invoice search</h3><p>Find a retainer, a vendor name or the note explaining a one-off charge after the month closes.</p></div>
      </article>
      <article class="card feature reveal">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 4v12"/><path d="M7 9l5-5 5 5"/><path d="M4 20h16"/></svg>
        <div><h3>Statement intake</h3><p>Keep the statement a client sends with the invoices it supports. The original file remains part of the month’s papers.</p></div>
      </article>
      <article class="card feature reveal">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18"/><path d="M8 4v5"/></svg>
        <div><h3>One close calendar</h3><p>Bring separate company books into one close calendar, then send the remaining balances to the partner for review.</p></div>
      </article>
    </div>
  </div>
</section>

<section class="section month-cycle">
  <div class="section-inner">
    <h2>From open books to sign-off.</h2>
    <p class="sub">The same routine for each period, whether a studio balances one company or a practice manages a house of them.</p>
    <ol class="steps">
      <li class="card reveal"><span>01</span><h3>Open the entities</h3><p>Each company you still reconcile by hand gets a place on the desk. Profiles stay attached to the people who bill them.</p></li>
      <li class="card reveal"><span>02</span><h3>Post and collect</h3><p>Invoices go out. Statements come back. Search still works when someone asks about a line from March.</p></li>
      <li class="card reveal"><span>03</span><h3>Sign the close</h3><p>The partner reviews what is open, what was collected, and what is waiting on a statement.</p></li>
    </ol>
  </div>
</section>

<section class="section band ledger-signin" id="sign-in">
  <div class="section-inner signin-grid">
    <div>
      <p class="eyebrow">Client sign-in</p>
      <h2>Return to your desk.</h2>
      <p class="muted">Sign in to manage invoices. API docs in /api/help.php</p>
      <p><a href="/search.php">Search invoices</a> · <a href="/profile.php?id=2">Profiles</a> · <a href="/upload.php">Statements</a></p>
    </div>
    <div class="card">
      <form method="post" action="/login.php" class="form-stack">
        <label>Email <input name="email" value="alice@ledger.local" autocomplete="username"></label>
        <label>Password <input name="password" type="password" autocomplete="current-password"></label>
        <button class="btn btn-primary" type="submit">Login</button>
      </form>
      <p class="muted signin-help"><a href="/reset.php">Reset access</a> if the practice issued you a token.</p>
    </div>
  </div>
</section>

<section class="section ledger-pricing">
  <div class="section-inner">
    <h2>Choose by the books you keep.</h2>
    <p class="sub">A single entity, a growing practice, or several books under one firm invoice.</p>
    <div class="plan-list">
      <article class="card plan reveal">
        <h3>Studio</h3>
        <span class="amount">$0</span>
        <span class="per">Single entity</span>
        <p>For the practice that is still one company and one close.</p>
      </article>
      <article class="card plan is-featured reveal">
        <h3>Practice</h3>
        <span class="amount">$49</span>
        <span class="per">per entity / month</span>
        <p>Search, statements, and a partner desk for advisories with a real book of clients.</p>
      </article>
      <article class="card plan reveal">
        <h3>House</h3>
        <span class="amount">$190</span>
        <span class="per">up to twelve entities</span>
        <p>One invoice for the firm. Every entity still has its own books.</p>
      </article>
    </div>
    <p class="compare-plans"><a class="btn btn-ghost" href="/pricing.php">Compare plans</a></p>
  </div>
</section>
<?php ledger_footer(); ?>
<script src="/static/chrome.js"></script>
<!-- TODO: remove debug panel /debug.php?key= -->
<!-- staging reset helper used email reset tokens in JS bundle -->
<script src="/static/app.js"></script>
</body></html>

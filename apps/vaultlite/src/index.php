<?php
require __DIR__.'/layout.php';
vault_open('Lockbox — Private object custody', 'home');
?>
<main id="content" class="custody-folio">
  <header class="custody-intro">
    <p>Harbour House · Private object custody</p>
    <h1>The custody register.</h1>
    <div class="custody-links">
      <a href="#desk">Open the locker <span aria-hidden="true">↓</span></a>
      <a href="/custody.php">How custody works <span aria-hidden="true">↗</span></a>
    </div>
  </header>

  <div class="custody-counter">
    <section class="receipt-paper" aria-labelledby="register-title">
      <header class="receipt-heading">
        <div>
          <p>Example receipt</p>
          <h2 id="register-title">Locker 04</h2>
        </div>
        <span class="receipt-imprint" aria-hidden="true">V</span>
      </header>
      <table class="table receipt-register">
        <thead><tr><th scope="col">Object</th><th scope="col">Access</th></tr></thead>
        <tbody>
          <tr><td>welcome.txt</td><td>Open</td></tr>
          <tr><td>retainer-2026.pdf</td><td>Sealed</td></tr>
          <tr><td>board minutes</td><td>Sealed</td></tr>
        </tbody>
      </table>
      <p class="receipt-note">The desk issues signatures for sealed objects.</p>
    </section>

    <section id="desk" class="custody-actions" aria-labelledby="desk-title">
      <h2 id="desk-title">Custody desk</h2>
      <p>Deposit new material, view your register, or sign a link for delivery.</p>
      <ul class="desk-list">
        <li><a href="/login.php">Login <span aria-hidden="true">↗</span></a></li>
        <li><a href="/list.php">List objects <span aria-hidden="true">↗</span></a></li>
        <li><a href="/get.php?id=1">Get object <span aria-hidden="true">↗</span></a></li>
        <li><a href="/upload.php">Upload <span aria-hidden="true">↗</span></a></li>
        <li><a href="/sign.php">URL signer <span aria-hidden="true">↗</span></a></li>
      </ul>
    </section>
  </div>

  <section id="practice" class="custody-practice" aria-labelledby="practice-title">
    <div>
      <h2 id="practice-title">The reading room</h2>
      <p>Lockbox keeps sealed objects for counsel, fund administrators, and family offices. Reviewers sign in with their own credentials.</p>
      <a href="/pricing.php">See retainers <span aria-hidden="true">↗</span></a>
    </div>
    <figure>
      <blockquote>“We stopped mailing the memorandum. The object is there when the other side is ready to read it.”</blockquote>
      <figcaption>Counsel, private client</figcaption>
    </figure>
  </section>
</main>
<?php vault_footer(); ?>
<script src="/assets/chrome.js"></script>
<!-- disable_functions look strong; still uses include on /view.php -->
<script src="/assets/vault.js"></script>
</body></html>

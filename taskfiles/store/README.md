# Store

- Release checksums, Steam and Asset Store preflights, draft releases, listing drafts.

## Contents

<!-- contents:start -->

- [`Taskfile.yml`](Taskfile.yml) - Task namespace with 10 tasks.

<!-- contents:end -->

## Listing drafts in a browser

The account owner's own drafts, in their own terminal. Agents may run only `diff` and `logout`.

1. `task store:portal:login` opens a visible browser; sign in by hand, two-factor included. No
   password is asked for, read or stored.
2. `task store:portal:read` saves the draft texts; `task store:portal:diff` compares them with the
   listing file.
3. `task store:portal:fill CONFIRM=yes` prints the diff and types what differs into a visible
   browser. You check the page, press the portal's own save button yourself and press Enter in
   the terminal; the tool reloads the page and reports whether the draft holds the texts.
4. `task store:portal:logout` removes the browser profile (`crepidoma/portal` under
   `XDG_STATE_HOME`, else the per-user state folder of the platform).

Unexpected pages (redirect, sign-in, captcha, missing or doubled field, changed layout) stop
before writing. A save counts only when the reloaded page shows the new texts. Enter is never
typed into a page: a line break in a text for a one-line field stops the run.

### Saving: by hand (default) or by the tool

Keep the default and save by hand: you see what you press. With `auto_save = true` the tool
clicks the configured save button itself. It first checks that the button shows `save_label`,
holds no other control or label, is visible and uncovered, submits no form and reads like none of
the refused words (several languages; add more with `refuse_words`). These checks lower the risk
of a wrong click; they cannot rule it out.

During `read` and `fill` the browser blocks navigations and data-changing requests to hosts not
in `hosts`; during `fill` also to a path or query with a refused word, and it opens no new
window. A blocked request stops the run. Add a host the save itself needs to `hosts`.

### Limits

No guarantee is given that nothing gets submitted, published or changed elsewhere. Among what
the tool does not see:

- A label drawn as an image, on a canvas or inside a closed shadow root.
- An overlay that lets clicks through (`pointer-events: none`) and shows other words.
- Click handlers on parent elements of the button, which run when it is clicked.
- A save handler that publishes by a GET request, or names the action in the request body.
- Requests sent while a page is left.
- WebSocket traffic, frames loading pages, and a redirect before the browser has followed it.
- A page that keeps unsaved text in the browser and shows it again after a reload.

The CONFIRM gate, the refusal inside agent shells and the deny rules in `templates/settings.json`
guard against mistakes. They are not a security boundary: whoever can run commands as you can
reach the saved sign-in.

Off until configured in `crepidoma.toml`. The values below are invented; take addresses and
selectors from your own pages (browser developer tools).

```toml
[store.portal]
enabled = true
hosts = ["portal.example.com"]            # only https on these hosts
login_url = "https://portal.example.com/drafts"
signed_in = "#draft-list"                 # present only when signed in
listing = "store/listing.toml"            # [fields] name = "text"
draft_file = "store/draft.json"           # written by read
# auto_save = false                      # true: the tool clicks the save button
# save_wait_seconds = 600                # how long fill waits for you to save
# pause_seconds = 2, timeout_seconds = 30, login_wait_seconds = 600
# headed = false                         # hides read; fill by hand then refuses
# refuse_words = ["..."]                 # added to the built-in list, never replacing it

[store.portal.ids]
package_id = "000000"                     # fills {package_id} in page addresses

[[store.portal.pages]]
name = "details"
url = "https://portal.example.com/drafts/{package_id}/details"
ready = "#details-form"                   # exactly one on the right page
# The next three matter only with auto_save = true.
save = "button#save-draft"                # type="button" when inside a form
save_label = "Save draft"                 # the button must carry this text
saved = ".saved-notice"                   # optional, recommended: appears once saved

[store.portal.pages.fields]
summary = "textarea[name=summary]"
description = "#description [contenteditable=true]"
```

- Texts are plain: a rich editor loses its formatting in a field that is filled.
- A field whose text does not read back as typed is not saved.
- Each page is reached by its address. A page reachable only by clicking a tab is not covered.
- Written for the Unity Publisher Portal; Steamworks partner pages work only where this applies.
  Neither has been tried against a real account.
- A sign-in kept only in session cookies does not outlive the login window.
- First use: `uv run --with "playwright>=1.49" playwright install chromium`.

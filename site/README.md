# Public launcher

Build the [Roku developer ZIP](../roku/README.md) first. From the app directory, run `python3 -B site/build.py > /tmp/landing.mjs` and deploy the result as a static ES module Worker. It serves only the files in the build list. There is no upstream or library session. Preserve the content policy and disable HTML transformation. The [key art](ARTWORK.md) is independent of the private library.

Run `node site/test.mjs` with Playwright and Chromium installed to exercise the built module offline. Tests cover desktop and mobile layouts, keyboard switching, the developer download and the local address form. Web connections use a direct browser navigation to a loopback origin. Start the private tunnel before launching the app from a different computer.

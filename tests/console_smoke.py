"""Optional local smoke check. Start a fresh compact stack first, with demo auth off."""

import os

from playwright.sync_api import expect, sync_playwright


def walkthrough(browser, width):
    tab = browser.new_page(viewport={"width": width, "height": 920})
    errors = []
    tab.on("pageerror", lambda e: errors.append(str(e)))
    tab.set_default_timeout(12000)

    def click(label):
        tab.get_by_role("button", name=label, exact=True).first.click()

    def visible(label):
        expect(tab.get_by_text(label, exact=True).first).to_be_visible(timeout=12000)

    def fits():
        assert tab.evaluate("document.documentElement.scrollWidth <= window.innerWidth")

    try:
        tab.goto("http://127.0.0.1:8000/")
        visible("API online")
        click("Start sale")
        click("Reserve one")
        visible("asha")
        first_sale = tab.get_by_label("Recent sales").input_value()
        click("New sale")
        click("Start sale")
        expect(tab.get_by_label("Recent sales")).not_to_have_value(first_sale)
        tab.get_by_label("Recent sales").select_option(first_sale)
        visible("asha")
        click("Race 20 buyers")
        visible("11 holds · 9 sold out · 0 errors")
        fits()
        tab.get_by_label("Find buyer").fill("asha")
        click("Find receipt")
        visible("Show latest")
        expect(tab.locator("tbody tr")).to_have_count(1)
        visible("asha")
        click("Show latest")
        expect(tab.locator("tbody tr")).to_have_count(12)
        tab.get_by_label("Checkout scenario").select_option("lost_reply")
        click("Checkout")
        visible("Existing charge verified without charging twice")
        visible("Receipt delivered to the demo inbox")
        visible("Demo inbox · complete")
        fits()
        tab.get_by_text("FlashReserve", exact=True).click()
        click("View order")
        visible("Demo inbox · complete")
        tab.get_by_text("FlashReserve", exact=True).click()
        tab.get_by_label("Checkout scenario").select_option("outage")
        click("Checkout")
        click("Show parked orders")
        visible("Parked")
        click("Restore and replay")
        visible("Receipt delivered to the demo inbox")
        visible("No parked orders.")
        tab.get_by_text("PredictOps", exact=True).click()
        click("Estimate risk")
        visible("Distance")
        click("Ask")
        visible("Retrieved sources")
        fits()
        with tab.expect_download() as download:
            click("Sample CSV")
        data = download.value.path().read_bytes()
        tab.get_by_label("Training file").set_input_files(
            {"name": "orders.csv", "mimeType": "text/csv", "buffer": data}
        )
        click("Preview changes")
        visible("0 added · 0 updated · 0 removed · 720 unchanged")
        click("Reuse model v1")
        visible("Reused existing model v1")
        rows = data.decode().splitlines()
        changed = rows[1].split(",")
        changed[2] = str(width // 10)
        rows[1] = ",".join(changed)
        tab.get_by_label("Training file").set_input_files(
            {
                "name": "updated.csv",
                "mimeType": "text/csv",
                "buffer": "\n".join(rows).encode(),
            }
        )
        click("Preview changes")
        visible("0 added · 1 updated · 0 removed · 719 unchanged")
        fits()
        click("Train model")
        expect(tab.get_by_text("Trained model v", exact=False)).to_be_visible()
        click("Estimate risk")
        visible("Distance")
        tab.locator("tbody tr").filter(
            has=tab.get_by_text("v1", exact=True)
        ).get_by_role("button", name="Activate").click()
        visible("Activated model v1")
        click("Estimate risk")
        visible("Distance")
        fits()
        assert not errors, errors
        print(f"Passed at {width}px")
    finally:
        tab.close()


if __name__ == "__main__":
    with sync_playwright() as p:
        chromium = p.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"))
        for viewport in (1360, 390):
            walkthrough(chromium, viewport)
        chromium.close()

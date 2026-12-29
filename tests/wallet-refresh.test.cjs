const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = fs.readFileSync(path.join(__dirname, "../shkeeper/static/js/custom-wallets.js"), "utf8");

for (const first of ["status", "rate"]) {
    test("wallet totals refresh in the same cycle when " + first + " arrives first", () => {
        const fields = {
            "coin-amount-value": [{ id: "TRX", textContent: "--", get innerHTML() { return this.textContent; } }],
            "current-exchange-value": [{ id: "TRXUSDT", innerHTML: "--" }],
            "total-usd-value": [{ textContent: "--", set innerHTML(text) { this.textContent = text; } }],
            "server-status": [{ style: {} }],
            "wallet-status": [{ style: {} }],
        };
        const timers = [];
        const pending = {};
        const context = {
            window: { addEventListener() {} },
            document: { getElementsByClassName: name => fields[name] },
            setInterval: fn => timers.push(fn),
            XMLHttpRequest: class {
                open(method, url) { this.url = url; }
                send() {
                    pending[this.url] = data => {
                        this.status = 200;
                        this.responseText = JSON.stringify(data);
                        this.onload();
                    };
                }
            },
        };
        vm.runInNewContext(script, context);
        context.refreshRates();
        context.refreshWalletInfo();
        for (const [amount, expected] of [["125.00", "31.25"], [false, "--"], [0, "0.00"], ["150.00", "37.50"]]) {
            const status = () => pending["/api/v1/TRX/status"]({ amount, server: "Synced" });
            const rate = () => pending["/TRX/get-rate"]({ TRX: 0.25 });
            for (const deliver of first === "status" ? [status, rate] : [rate, status]) deliver();
            assert.equal(fields["total-usd-value"][0].textContent, expected);
            timers.forEach(poll => poll());
        }
    });
}

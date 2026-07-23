document.addEventListener("DOMContentLoaded", () => {
    const state = {
        transactions: [],
        workflows: [],
        templates: [],
        settings: null,
        selectedTransaction: null,
        selectedCanvasNodeId: null,
        refreshInterval: null,
        canvasNodes: {},
        canvasConnections: []
    };

    const defaultParams = {
        manual_trigger: {},
        webhook: {},
        set: {fields: {status: "new"}},
        if: {path: "payload.severity", operator: "eq", value: "critical"},
        http_post: {url: "https://example.com/webhook", body: {message: "hello"}},
        append_ledger: {file: "data/workflow-runs.jsonl", data: {message: "Workflow ran"}},
        slack: {webhook_url: "https://hooks.slack.com/services/replace-me", text: "Automation alert"},
        telegram: {bot_token: "replace-me", chat_id: "replace-me", text: "Automation alert"},
        google_sheets: {spreadsheet_id: "replace-me", range: "Sheet1!A1", access_token: "replace-me", values: [["Automation alert"]]}
    };

    const el = {
        navButtons: document.querySelectorAll(".nav-btn"),
        viewSections: document.querySelectorAll(".view-section"),
        chkAutoRefresh: document.getElementById("chk-auto-refresh"),
        btnManualRefresh: document.getElementById("btn-manual-refresh"),
        metricTotalRuns: document.getElementById("metric-total-runs"),
        metricSuccessRate: document.getElementById("metric-success-rate"),
        metricAvgTime: document.getElementById("metric-avg-time"),
        metricBrain: document.getElementById("metric-brain"),
        metricBrainUrl: document.getElementById("metric-brain-url"),
        briefModel: document.getElementById("brief-model"),
        briefShell: document.getElementById("brief-shell"),
        transactionsTbody: document.getElementById("transactions-list-tbody"),
        inputSearch: document.getElementById("input-search-workflow"),
        selectStatus: document.getElementById("select-filter-status"),
        btnClearLogs: document.getElementById("btn-clear-logs-sidebar"),
        workflowsTbody: document.getElementById("workflows-list-tbody"),
        btnLoadWorkflows: document.getElementById("btn-load-workflows"),
        btnResetCanvas: document.getElementById("btn-reset-canvas"),
        workflowForm: document.getElementById("form-workflow-create"),
        workflowName: document.getElementById("workflow-name"),
        workflowJson: document.getElementById("workflow-json"),
        workflowCanvas: document.getElementById("workflow-canvas"),
        workflowLines: document.getElementById("workflow-lines"),
        workflowAiPrompt: document.getElementById("workflow-ai-prompt"),
        workflowAiStatus: document.getElementById("workflow-ai-status"),
        btnGenerateWorkflow: document.getElementById("btn-generate-workflow"),
        btnLoadTemplates: document.getElementById("btn-load-templates"),
        templateList: document.getElementById("template-list"),
        paletteButtons: document.querySelectorAll(".node-palette-btn"),
        selectedNodePanel: document.getElementById("selected-node-panel"),
        selectedNodeFields: document.getElementById("selected-node-fields"),
        nodeLabel: document.getElementById("node-label"),
        nodeParams: document.getElementById("node-params"),
        btnApplyNode: document.getElementById("btn-apply-node"),
        connectionSource: document.getElementById("connection-source"),
        connectionTarget: document.getElementById("connection-target"),
        connectionBranch: document.getElementById("connection-branch"),
        btnAddConnection: document.getElementById("btn-add-connection"),
        btnDeleteNode: document.getElementById("btn-delete-node"),
        connectionList: document.getElementById("connection-list"),
        formSandbox: document.getElementById("form-sandbox-trigger"),
        sandboxWorkflow: document.getElementById("sandbox-workflow-name"),
        sandboxPayload: document.getElementById("sandbox-payload"),
        btnTriggerSubmit: document.getElementById("btn-trigger-submit"),
        btnLoadPreset: document.getElementById("btn-load-preset"),
        presetCards: document.querySelectorAll(".preset-card"),
        drawer: document.getElementById("transaction-detail-drawer"),
        drawerContent: document.getElementById("drawer-details-content"),
        btnCloseDrawer: document.getElementById("btn-close-drawer"),
        modalOverlay: document.getElementById("confirm-modal-overlay"),
        btnConfirmCancel: document.getElementById("btn-confirm-cancel"),
        btnConfirmDelete: document.getElementById("btn-confirm-delete")
    };

    const payloadPresets = {
        deploy: {
            workflow: "deploy-event",
            body: {
                event: "push",
                repository: "acme-api",
                ref: "refs/heads/main",
                commit: {
                    id: "cf380d19",
                    message: "Fix token validation bug in auth middleware",
                    author: "alice@acme.com",
                    timestamp: new Date().toISOString()
                },
                environment: "production"
            }
        },
        failed_alert: {
            workflow: "alert-event",
            body: {
                source: "sentry",
                severity: "critical",
                error: {type: "ZeroDivisionError", message: "division by zero"},
                project: "billing-service",
                triggered_at: new Date().toISOString()
            }
        },
        unknown: {
            workflow: "ambiguous-event",
            body: {ping: "test", message: "Just checking."}
        }
    };

    init();

    function init() {
        setupNavigation();
        setupEvents();
        resetCanvas();
        fetchSettings();
        fetchTransactions();
        fetchWorkflows();
        fetchTemplates();
        setupAutoRefresh();
    }

    function setupNavigation() {
        el.navButtons.forEach(btn => {
            btn.addEventListener("click", () => {
                const target = btn.getAttribute("data-target");
                el.navButtons.forEach(item => item.classList.remove("active"));
                btn.classList.add("active");
                el.viewSections.forEach(view => view.classList.toggle("active", view.id === `view-${target}`));
                requestAnimationFrame(drawConnections);
            });
        });
    }

    function setupEvents() {
        el.btnManualRefresh.addEventListener("click", () => {
            fetchTransactions();
            fetchWorkflows();
        });
        el.inputSearch.addEventListener("input", renderTransactions);
        el.selectStatus.addEventListener("change", renderTransactions);
        el.chkAutoRefresh.addEventListener("change", setupAutoRefresh);
        el.btnClearLogs.addEventListener("click", () => el.modalOverlay.classList.add("open"));
        el.btnConfirmCancel.addEventListener("click", () => el.modalOverlay.classList.remove("open"));
        el.btnConfirmDelete.addEventListener("click", clearAllLogs);
        el.btnLoadWorkflows.addEventListener("click", fetchWorkflows);
        el.btnResetCanvas.addEventListener("click", resetCanvas);
        el.workflowForm.addEventListener("submit", createWorkflow);
        el.btnGenerateWorkflow.addEventListener("click", generateWorkflowFromPrompt);
        el.btnLoadTemplates.addEventListener("click", fetchTemplates);
        el.paletteButtons.forEach(btn => btn.addEventListener("click", () => addCanvasNode(btn.dataset.nodeType)));
        el.btnApplyNode.addEventListener("click", applySelectedNodeSettings);
        el.btnAddConnection.addEventListener("click", addManualConnection);
        el.btnDeleteNode.addEventListener("click", deleteSelectedNode);
        el.btnLoadPreset.addEventListener("click", () => loadPresetPayload("deploy"));
        el.presetCards.forEach(card => {
            card.addEventListener("click", () => loadPresetPayload(card.getAttribute("data-preset")));
        });
        el.formSandbox.addEventListener("submit", dispatchWebhook);
        el.btnCloseDrawer.addEventListener("click", closeDrawer);
        window.addEventListener("resize", drawConnections);
    }

    function resetCanvas() {
        state.canvasNodes = {};
        state.canvasConnections = [];
        state.selectedCanvasNodeId = null;
        addCanvasNode("manual_trigger", {id: "manual", x: 60, y: 90, name: "Manual Trigger"});
        addCanvasNode("append_ledger", {id: "ledger", x: 350, y: 90, name: "Append Local Ledger"});
        state.canvasConnections = [{source: "manual", target: "ledger", branch: ""}];
        state.selectedCanvasNodeId = "ledger";
        renderCanvas();
        updateSelectedNodePanel();
    }

    function loadGraphToCanvas(graph) {
        state.canvasNodes = {};
        state.canvasConnections = [];
        Object.entries(graph.nodes || {}).forEach(([id, rawNode], index) => {
            const position = rawNode.position || {};
            state.canvasNodes[id] = {
                id,
                name: rawNode.name || rawNode.type || id,
                type: rawNode.type || "set",
                params: structuredCloneSafe(rawNode.params || {}),
                x: Number(position.x ?? 80 + index * 220),
                y: Number(position.y ?? 90 + (index % 3) * 110)
            };
        });
        state.canvasConnections = (graph.connections || []).map(conn => ({
            source: conn.source,
            target: conn.target,
            branch: conn.branch || ""
        }));
        state.selectedCanvasNodeId = Object.keys(state.canvasNodes)[0] || null;
        renderCanvas();
        updateSelectedNodePanel();
    }

    function generateWorkflowFromPrompt() {
        const prompt = el.workflowAiPrompt.value.trim();
        if (!prompt) {
            alert("Describe the workflow you want to generate.");
            return;
        }
        el.btnGenerateWorkflow.disabled = true;
        el.workflowAiStatus.textContent = "Generating workflow...";
        fetch("/api/v1/workflows/generate", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({prompt})
        })
            .then(res => {
                if (!res.ok) return res.json().then(data => Promise.reject(new Error(data.detail || "Generation failed")));
                return res.json();
            })
            .then(graph => {
                el.workflowName.value = graph.name || "generated-workflow";
                loadGraphToCanvas(graph);
                el.workflowAiStatus.textContent = graph.summary || "Workflow generated.";
            })
            .catch(err => {
                el.workflowAiStatus.textContent = "";
                alert(`Could not generate workflow: ${err.message}`);
            })
            .finally(() => {
                el.btnGenerateWorkflow.disabled = false;
            });
    }

    function addCanvasNode(type, override = {}) {
        const index = Object.keys(state.canvasNodes).length + 1;
        const id = override.id || `${type}_${Date.now()}_${index}`;
        const label = override.name || type.split("_").map(capitalize).join(" ");
        state.canvasNodes[id] = {
            id,
            name: label,
            type,
            params: structuredCloneSafe(defaultParams[type] || {}),
            x: override.x ?? 80 + (index - 1) * 220,
            y: override.y ?? 90 + ((index - 1) % 3) * 110
        };
        state.selectedCanvasNodeId = id;
        renderCanvas();
        updateSelectedNodePanel();
    }

    function renderCanvas() {
        el.workflowCanvas.innerHTML = "";
        Object.values(state.canvasNodes).forEach(node => {
            const item = document.createElement("button");
            item.type = "button";
            item.className = `canvas-node ${node.id === state.selectedCanvasNodeId ? "selected" : ""}`;
            item.dataset.id = node.id;
            item.style.left = `${node.x}px`;
            item.style.top = `${node.y}px`;
            item.innerHTML = `
                <span class="canvas-node-type">${escapeHTML(node.type)}</span>
                <strong>${escapeHTML(node.name)}</strong>
            `;
            item.addEventListener("click", () => {
                state.selectedCanvasNodeId = node.id;
                renderCanvas();
                updateSelectedNodePanel();
            });
            makeDraggable(item, node);
            el.workflowCanvas.appendChild(item);
        });
        syncWorkflowJson();
        renderConnectionControls();
        requestAnimationFrame(drawConnections);
    }

    function makeDraggable(element, node) {
        let dragging = false;
        let startX = 0;
        let startY = 0;
        let baseX = 0;
        let baseY = 0;

        element.addEventListener("pointerdown", event => {
            dragging = true;
            startX = event.clientX;
            startY = event.clientY;
            baseX = node.x;
            baseY = node.y;
            element.setPointerCapture(event.pointerId);
        });

        element.addEventListener("pointermove", event => {
            if (!dragging) return;
            const bounds = el.workflowCanvas.getBoundingClientRect();
            node.x = clamp(baseX + event.clientX - startX, 12, bounds.width - 190);
            node.y = clamp(baseY + event.clientY - startY, 12, bounds.height - 82);
            element.style.left = `${node.x}px`;
            element.style.top = `${node.y}px`;
            syncWorkflowJson();
            drawConnections();
        });

        element.addEventListener("pointerup", event => {
            dragging = false;
            element.releasePointerCapture(event.pointerId);
        });
    }

    function drawConnections() {
        const nodes = Object.values(state.canvasNodes);
        const connections = state.canvasConnections;
        el.workflowLines.setAttribute("viewBox", `0 0 ${el.workflowCanvas.clientWidth} ${el.workflowCanvas.clientHeight}`);
        el.workflowLines.innerHTML = connections.map(conn => {
            const source = nodes.find(node => node.id === conn.source);
            const target = nodes.find(node => node.id === conn.target);
            if (!source || !target) return "";
            const x1 = source.x + 190;
            const y1 = source.y + 40;
            const x2 = target.x;
            const y2 = target.y + 40;
            const mid = Math.max(40, (x2 - x1) / 2);
            const labelX = (x1 + x2) / 2;
            const labelY = (y1 + y2) / 2 - 8;
            const label = conn.branch ? `<text x="${labelX}" y="${labelY}">${escapeHTML(conn.branch)}</text>` : "";
            return `<path d="M ${x1} ${y1} C ${x1 + mid} ${y1}, ${x2 - mid} ${y2}, ${x2} ${y2}" />${label}`;
        }).join("");
    }

    function updateSelectedNodePanel() {
        const node = state.canvasNodes[state.selectedCanvasNodeId];
        el.selectedNodePanel.classList.toggle("has-selection", Boolean(node));
        if (!node) return;
        el.nodeLabel.value = node.name;
        el.nodeParams.value = JSON.stringify(node.params, null, 2);
        renderConnectionControls();
    }

    function applySelectedNodeSettings() {
        const node = state.canvasNodes[state.selectedCanvasNodeId];
        if (!node) return;
        let params;
        try {
            params = JSON.parse(el.nodeParams.value || "{}");
        } catch {
            alert("Node params JSON is invalid.");
            return;
        }
        node.name = el.nodeLabel.value.trim() || node.type;
        node.params = params;
        renderCanvas();
        updateSelectedNodePanel();
    }

    function renderConnectionControls() {
        const nodes = Object.values(state.canvasNodes);
        const options = nodes.map(node => `<option value="${escapeHTML(node.id)}">${escapeHTML(node.name)}</option>`).join("");
        el.connectionSource.innerHTML = options;
        el.connectionTarget.innerHTML = options;
        if (state.selectedCanvasNodeId && state.canvasNodes[state.selectedCanvasNodeId]) {
            el.connectionSource.value = state.selectedCanvasNodeId;
        }
        const rows = state.canvasConnections.map((conn, index) => {
            const source = state.canvasNodes[conn.source];
            const target = state.canvasNodes[conn.target];
            if (!source || !target) return "";
            const branch = conn.branch ? ` (${escapeHTML(conn.branch)})` : "";
            return `
                <div class="connection-row">
                    <span>${escapeHTML(source.name)} -> ${escapeHTML(target.name)}${branch}</span>
                    <button type="button" class="connection-remove" data-index="${index}">Remove</button>
                </div>
            `;
        }).join("");
        el.connectionList.innerHTML = rows || `<div class="connection-empty">No connections yet.</div>`;
        document.querySelectorAll(".connection-remove").forEach(btn => {
            btn.addEventListener("click", () => {
                state.canvasConnections.splice(Number(btn.dataset.index), 1);
                renderCanvas();
            });
        });
    }

    function addManualConnection() {
        const source = el.connectionSource.value;
        const target = el.connectionTarget.value;
        const branch = el.connectionBranch.value;
        if (!source || !target || source === target) {
            alert("Choose two different nodes to connect.");
            return;
        }
        const exists = state.canvasConnections.some(conn => {
            return conn.source === source && conn.target === target && (conn.branch || "") === branch;
        });
        if (!exists) {
            state.canvasConnections.push({source, target, branch});
            renderCanvas();
        }
    }

    function deleteSelectedNode() {
        const id = state.selectedCanvasNodeId;
        if (!id || !state.canvasNodes[id]) return;
        if (Object.keys(state.canvasNodes).length <= 1) {
            alert("Keep at least one node on the canvas.");
            return;
        }
        delete state.canvasNodes[id];
        state.canvasConnections = state.canvasConnections.filter(conn => conn.source !== id && conn.target !== id);
        state.selectedCanvasNodeId = Object.keys(state.canvasNodes)[0] || null;
        renderCanvas();
        updateSelectedNodePanel();
    }

    function graphFromCanvas() {
        const ordered = Object.values(state.canvasNodes).sort((a, b) => a.x - b.x || a.y - b.y);
        const nodes = {};
        ordered.forEach(node => {
            nodes[node.id] = {
                name: node.name,
                type: node.type,
                params: node.params,
                position: {x: node.x, y: node.y}
            };
        });
        const validIds = new Set(ordered.map(node => node.id));
        const connections = state.canvasConnections
            .filter(conn => validIds.has(conn.source) && validIds.has(conn.target))
            .map(conn => ({
                source: conn.source,
                target: conn.target,
                ...(conn.branch ? {branch: conn.branch} : {})
            }));
        return {nodes, connections};
    }

    function syncWorkflowJson() {
        el.workflowJson.value = JSON.stringify(graphFromCanvas(), null, 2);
    }

    function fetchTemplates() {
        return fetch("/api/v1/workflow-templates")
            .then(res => res.ok ? res.json() : Promise.reject(new Error("Templates fetch failed")))
            .then(data => {
                state.templates = data;
                renderTemplates();
            })
            .catch(() => {
                el.templateList.innerHTML = `<div class="connection-empty">Could not load templates.</div>`;
            });
    }

    function renderTemplates() {
        if (!state.templates.length) {
            el.templateList.innerHTML = `<div class="connection-empty">No templates available.</div>`;
            return;
        }
        el.templateList.innerHTML = state.templates.map(template => `
            <div class="template-card">
                <div>
                    <span class="template-category">${escapeHTML(template.category)}</span>
                    <strong>${escapeHTML(template.name)}</strong>
                    <p>${escapeHTML(template.description)}</p>
                </div>
                <button class="btn btn-secondary btn-load-template" type="button" data-id="${escapeHTML(template.id)}">Load</button>
            </div>
        `).join("");
        document.querySelectorAll(".btn-load-template").forEach(btn => {
            btn.addEventListener("click", () => {
                const template = state.templates.find(item => item.id === btn.dataset.id);
                if (!template) return;
                el.workflowName.value = template.id;
                loadGraphToCanvas(template);
                el.workflowAiStatus.textContent = `Loaded template: ${template.name}`;
            });
        });
    }

    function fetchSettings() {
        fetch("/api/v1/settings")
            .then(res => res.ok ? res.json() : Promise.reject(new Error("Settings fetch failed")))
            .then(settings => {
                state.settings = settings;
                el.metricBrain.textContent = settings.ai_model.toUpperCase();
                el.metricBrainUrl.textContent = settings.database_url;
                el.briefModel.textContent = settings.ai_model;
                el.briefShell.textContent = settings.allow_shell_commands ? "enabled" : "disabled";
            })
            .catch(() => updateConnectionIndicator(false));
    }

    function fetchTransactions() {
        return fetch("/api/v1/transactions?limit=100")
            .then(res => res.ok ? res.json() : Promise.reject(new Error("Transactions fetch failed")))
            .then(data => {
                state.transactions = data;
                calculateMetrics(data);
                renderTransactions();
                updateConnectionIndicator(true);
            })
            .catch(() => updateConnectionIndicator(false));
    }

    function fetchWorkflows() {
        return fetch("/api/v1/workflows")
            .then(res => res.ok ? res.json() : Promise.reject(new Error("Workflows fetch failed")))
            .then(data => {
                state.workflows = data;
                renderWorkflows();
            })
            .catch(() => {
                el.workflowsTbody.innerHTML = `<tr><td colspan="5" class="table-empty">Could not load workflows.</td></tr>`;
            });
    }

    function createWorkflow(event) {
        event.preventDefault();
        let graph;
        try {
            graph = JSON.parse(el.workflowJson.value);
        } catch {
            alert("Workflow graph JSON is invalid.");
            return;
        }
        fetch("/api/v1/workflows", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({
                name: el.workflowName.value.trim(),
                nodes: graph.nodes || {},
                connections: graph.connections || []
            })
        })
            .then(res => {
                if (!res.ok) return res.json().then(data => Promise.reject(new Error(data.detail || "Save failed")));
                return res.json();
            })
            .then(() => {
                alert("Workflow saved.");
                fetchWorkflows();
            })
            .catch(err => alert(`Could not save workflow: ${err.message}`));
    }

    function runWorkflow(id) {
        fetch(`/api/v1/workflows/${id}/run`, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({manual: true, triggered_at: new Date().toISOString()})
        })
            .then(res => res.ok ? res.json() : Promise.reject(new Error("Workflow run failed")))
            .then(data => {
                const tx = data.transaction_id ? ` Transaction #${data.transaction_id} was added to the ledger.` : "";
                alert(`Workflow finished with status: ${data.status}.${tx}`);
                fetchTransactions();
            })
            .catch(err => alert(err.message));
    }

    function calculateMetrics(logs) {
        const total = logs.length;
        el.metricTotalRuns.textContent = total;
        if (!total) {
            el.metricSuccessRate.textContent = "0%";
            el.metricAvgTime.textContent = "0 ms";
            return;
        }
        const successes = logs.filter(log => log.status === "Success").length;
        el.metricSuccessRate.textContent = `${Math.round((successes / total) * 100)}%`;
        const durations = logs.filter(log => log.processing_ms !== null);
        if (!durations.length) {
            el.metricAvgTime.textContent = "N/A";
            return;
        }
        const avg = Math.round(durations.reduce((sum, log) => sum + log.processing_ms, 0) / durations.length);
        el.metricAvgTime.textContent = `${avg} ms`;
    }

    function renderTransactions() {
        const query = el.inputSearch.value.toLowerCase().trim();
        const status = el.selectStatus.value;
        const rows = state.transactions.filter(log => {
            return log.workflow_name.toLowerCase().includes(query) && (status === "all" || log.status === status);
        });
        if (!rows.length) {
            el.transactionsTbody.innerHTML = `<tr><td colspan="6" class="table-empty">No transaction matches found.</td></tr>`;
            return;
        }
        el.transactionsTbody.innerHTML = rows.map(log => {
            const date = new Date(log.trigger_timestamp).toISOString().replace("T", " ").substring(0, 19);
            const duration = log.processing_ms !== null ? `${log.processing_ms}ms` : "--";
            const actionCount = log.action_results ? log.action_results.length : 0;
            return `
                <tr data-id="${log.id}">
                    <td><strong>#${log.id}</strong></td>
                    <td class="workflow-cell">${escapeHTML(log.workflow_name)}</td>
                    <td>${date}</td>
                    <td><span class="badge badge-${log.status.toLowerCase()}">${log.status}</span></td>
                    <td>${duration}</td>
                    <td class="action-cell">${actionCount} node(s)</td>
                </tr>
            `;
        }).join("");
        document.querySelectorAll("#transactions-list-tbody tr").forEach(row => {
            row.addEventListener("click", () => {
                const log = state.transactions.find(item => item.id === Number(row.getAttribute("data-id")));
                if (log) showDrawer(log);
            });
        });
    }

    function renderWorkflows() {
        if (!state.workflows.length) {
            el.workflowsTbody.innerHTML = `<tr><td colspan="5" class="table-empty">No workflows saved yet.</td></tr>`;
            return;
        }
        el.workflowsTbody.innerHTML = state.workflows.map(workflow => {
            const nodes = workflow.nodes && typeof workflow.nodes === "object" ? Object.keys(workflow.nodes).length : 0;
            const created = new Date(workflow.created_at).toISOString().substring(0, 19).replace("T", " ");
            return `
                <tr>
                    <td><strong>#${workflow.id}</strong></td>
                    <td>${escapeHTML(workflow.name)}</td>
                    <td>${nodes}</td>
                    <td>${created}</td>
                    <td><button class="btn btn-secondary btn-run-workflow" data-id="${workflow.id}">Run</button></td>
                </tr>
            `;
        }).join("");
        document.querySelectorAll(".btn-run-workflow").forEach(btn => {
            btn.addEventListener("click", event => {
                event.stopPropagation();
                runWorkflow(btn.getAttribute("data-id"));
            });
        });
    }

    function setupAutoRefresh() {
        if (state.refreshInterval) clearInterval(state.refreshInterval);
        state.refreshInterval = null;
        if (el.chkAutoRefresh.checked) {
            state.refreshInterval = setInterval(fetchTransactions, 5000);
        }
    }

    function updateConnectionIndicator(online) {
        const indicator = document.querySelector(".status-indicator");
        const statusText = document.querySelector(".status-text");
        indicator.className = online ? "status-indicator online" : "status-indicator offline";
        statusText.textContent = online ? "Connected" : "Connection Offline";
    }

    function loadPresetPayload(type) {
        const preset = payloadPresets[type];
        if (!preset) return;
        el.sandboxWorkflow.value = preset.workflow;
        el.sandboxPayload.value = JSON.stringify(preset.body, null, 2);
    }

    function dispatchWebhook(event) {
        event.preventDefault();
        let payload;
        try {
            payload = JSON.parse(el.sandboxPayload.value.trim());
        } catch {
            alert("Invalid JSON format in the payload editor.");
            return;
        }
        const workflowName = el.sandboxWorkflow.value.trim();
        if (!workflowName) {
            alert("Please provide a workflow trigger name.");
            return;
        }
        el.btnTriggerSubmit.disabled = true;
        el.btnTriggerSubmit.textContent = "Dispatching...";
        fetch(`/api/v1/webhook/${workflowName}`, {
            method: "POST",
            headers: {"Content-Type": "application/json", "Accept": "application/json"},
            body: JSON.stringify(payload)
        })
            .then(res => res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`)))
            .then(data => {
                alert(`Workflow '${workflowName}' dispatched. Status: ${data.status}`);
                document.querySelector('.nav-btn[data-target="dashboard"]').click();
                fetchTransactions();
            })
            .catch(err => alert(`Failed to dispatch payload: ${err.message}`))
            .finally(() => {
                el.btnTriggerSubmit.disabled = false;
                el.btnTriggerSubmit.textContent = "Dispatch Webhook Payload";
            });
    }

    function clearAllLogs() {
        el.btnConfirmDelete.disabled = true;
        el.btnConfirmDelete.textContent = "Clearing...";
        fetch("/api/v1/transactions/clear", {method: "POST"})
            .then(res => res.ok ? res.json() : Promise.reject(new Error("Failed to clear logs")))
            .then(() => {
                el.modalOverlay.classList.remove("open");
                closeDrawer();
                fetchTransactions();
            })
            .catch(err => alert(err.message))
            .finally(() => {
                el.btnConfirmDelete.disabled = false;
                el.btnConfirmDelete.textContent = "Clear Logs";
            });
    }

    function showDrawer(log) {
        state.selectedTransaction = log;
        el.drawer.classList.add("open");
        el.drawerContent.innerHTML = `
            <table class="drawer-meta-table">
                <tr><td class="label">Transaction ID</td><td class="value">#${log.id}</td></tr>
                <tr><td class="label">Workflow</td><td class="value">${escapeHTML(log.workflow_name)}</td></tr>
                <tr><td class="label">Status</td><td><span class="badge badge-${log.status.toLowerCase()}">${log.status}</span></td></tr>
                <tr><td class="label">Duration</td><td class="value">${log.processing_ms ?? "In progress"} ms</td></tr>
            </table>
            <hr style="border:0;border-top:1px solid var(--border-color)">
            ${executionTimeline(log)}
            ${jsonSection("Raw Webhook Payload", log.raw_payload)}
            ${log.ai_output ? jsonSection("AI / Workflow Output", log.ai_output) : ""}
            ${log.action_results ? jsonSection("Executor Result Output", log.action_results) : ""}
            ${log.error_message ? `<p style="color:var(--danger-color)">${escapeHTML(log.error_message)}</p>` : ""}
        `;
    }

    function executionTimeline(log) {
        const results = Array.isArray(log.action_results) ? log.action_results : [];
        if (!results.length) {
            return `
                <div>
                    <h4 class="detail-section-title">Execution Timeline</h4>
                    <div class="execution-empty">No node-level execution results were recorded for this run.</div>
                </div>
            `;
        }
        const steps = results.map((result, index) => {
            const success = Boolean(result.success);
            const statusClass = success ? "success" : "failed";
            const nodeName = result.node_name || result.name || result.type || `Step ${index + 1}`;
            const nodeId = result.node_id ? `#${result.node_id}` : `#${index + 1}`;
            const type = result.type || "node";
            const duration = Number.isFinite(result.duration_ms) ? `${result.duration_ms}ms` : "--";
            const output = result.output !== undefined && result.output !== null
                ? `<details><summary>Output</summary><pre>${escapeHTML(JSON.stringify(result.output, null, 2))}</pre></details>`
                : "";
            const error = result.error
                ? `<div class="execution-error">${escapeHTML(result.error)}</div>`
                : "";
            return `
                <div class="execution-step ${statusClass}">
                    <div class="execution-step-header">
                        <div>
                            <span class="execution-node-id">${escapeHTML(nodeId)}</span>
                            <strong>${escapeHTML(nodeName)}</strong>
                        </div>
                        <span class="badge badge-${success ? "success" : "failed"}">${success ? "Success" : "Failed"}</span>
                    </div>
                    <div class="execution-step-meta">
                        <span>${escapeHTML(type)}</span>
                        <span>${duration}</span>
                    </div>
                    ${error}
                    ${output}
                </div>
            `;
        }).join("");
        return `
            <div>
                <h4 class="detail-section-title">Execution Timeline</h4>
                <div class="execution-timeline">${steps}</div>
            </div>
        `;
    }

    function jsonSection(title, data) {
        return `
            <div>
                <h4 class="detail-section-title">${title}</h4>
                <div class="json-block"><pre><code>${escapeHTML(JSON.stringify(data, null, 2))}</code></pre></div>
            </div>
        `;
    }

    function closeDrawer() {
        el.drawer.classList.remove("open");
        state.selectedTransaction = null;
    }

    function structuredCloneSafe(value) {
        return JSON.parse(JSON.stringify(value));
    }

    function capitalize(value) {
        return value ? value.charAt(0).toUpperCase() + value.slice(1) : value;
    }

    function clamp(value, min, max) {
        return Math.min(Math.max(value, min), max);
    }

    function escapeHTML(value) {
        return String(value ?? "")
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#039;");
    }
});

/**
 * Live plan checklist UI for the agent.
 * 
 * Manages a collapsible plan card that shows execution steps and cost status.
 */

class PARAgentPlan {
    constructor() {
        this.plan = null;
        this.costWarning = null;
        this.isVisible = false;
        this.isExpanded = false;
        this.init();
    }

    init() {
        // Create the plan card element if it doesn't exist
        let planCard = document.getElementById('agent-plan-card');
        if (!planCard) {
            const chatElement = document.getElementById('chat');
            if (!chatElement) return;
            
            planCard = document.createElement('section');
            planCard.id = 'agent-plan-card';
            planCard.className = 'agent-plan-card';
            planCard.hidden = true;
            planCard.setAttribute('aria-live', 'polite');
            
            // Insert before chat
            chatElement.parentNode.insertBefore(planCard, chatElement);
        }
        
        this.element = planCard;
        this.bindEvents();
    }

    bindEvents() {
        // i18n.js dispatches this event on document.
        document.addEventListener('par:langchange', () => {
            this.render();
        });
    }

    text(thaiText, fallback) {
        if (window.PARI18n && typeof window.PARI18n.t === 'function') {
            return window.PARI18n.t(thaiText);
        }
        return fallback;
    }

    statusText(status) {
        const labels = {
            pending: ['รอดำเนินการ', 'Pending'],
            in_progress: ['กำลังทำ', 'In progress'],
            done: ['เสร็จสิ้น', 'Done'],
            failed: ['ล้มเหลว', 'Failed'],
            skipped: ['ข้ามขั้นตอน', 'Skipped']
        };
        const pair = labels[status] || [status, status];
        return this.text(pair[0], pair[1]);
    }

    setPlan(planData) {
        this.plan = planData;
        this.costWarning = null;
        this.updateVisibility();
        this.render();
    }

    updatePlan(planUpdate) {
        if (!this.plan) {
            this.plan = { steps: [] };
        }
        
        // Update steps
        if (planUpdate.steps) {
            // Replace all steps
            this.plan.steps = planUpdate.steps.map(step => ({
                id: step.id,
                title: step.title,
                status: step.status || 'pending',
                note: step.note || null
            }));
        }
        
        this.updateVisibility();
        this.render();
    }

    setCostWarning(warningData) {
        this.costWarning = warningData;
        this.render();
    }

    reset() {
        this.plan = null;
        this.costWarning = null;
        this.updateVisibility();
        this.render();
    }

    updateVisibility() {
        this.isVisible = !!this.plan && this.plan.steps && this.plan.steps.length > 0;
        if (this.element) {
            this.element.hidden = !this.isVisible;
        }
    }

    render() {
        if (!this.element || !this.isVisible) {
            if (this.element) {
                this.element.hidden = true;
            }
            return;
        }

        // Calculate progress
        const totalSteps = this.plan.steps.length;
        let completedSteps = 0;
        let activeStepTitle = '';
        
        this.plan.steps.forEach(step => {
            if (step.status === 'done' || step.status === 'skipped') {
                completedSteps++;
            }
            if (step.status === 'in_progress' || (!activeStepTitle && step.status === 'pending')) {
                activeStepTitle = step.title;
            }
        });

        // Build header
        const progressText = `${completedSteps}/${totalSteps}`;
        const headerText = activeStepTitle || this.text('กำลังดำเนินการตามแผน...', 'Executing plan...');

        // Build cost warning indicator
        let costWarningHtml = '';
        if (this.costWarning) {
            costWarningHtml = `
                <span class="agent-plan-cost-warning" title="${this.escapeHtml(this.costWarning.message || '')}">
                    ⚠️ ${this.escapeHtml(this.text('คำเตือนค่าใช้จ่าย', 'Cost warning'))}
                </span>
            `;
        }

        // Build expand/collapse button
        const expandText = this.isExpanded
            ? this.text('ยุบรายการ', 'Collapse')
            : this.text('ขยายรายการ', 'Expand');

        // Build header
        const headerHtml = `
            <div class="agent-plan-header" role="button" tabindex="0" aria-expanded="${this.isExpanded}">
                <div class="agent-plan-progress">${progressText}</div>
                <div class="agent-plan-title" title="${this.escapeHtml(headerText)}">${this.escapeHtml(headerText)}</div>
                ${costWarningHtml}
                <button class="agent-plan-toggle" aria-label="${expandText}">${this.isExpanded ? '−' : '+'}</button>
            </div>
        `;

        // Build steps list if expanded
        let stepsHtml = '';
        if (this.isExpanded) {
            stepsHtml = '<div class="agent-plan-steps">';
            this.plan.steps.forEach(step => {
                const statusClass = `agent-plan-step-status-${step.status}`;
                const statusText = this.statusText(step.status);
                let noteHtml = '';
                if (step.note) {
                    noteHtml = `<div class="agent-plan-step-note">${this.escapeHtml(step.note)}</div>`;
                }

                stepsHtml += `
                    <div class="agent-plan-step" data-step-id="${this.escapeHtml(step.id)}">
                        <div class="agent-plan-step-title">${this.escapeHtml(step.title)}</div>
                        <div class="agent-plan-step-status ${statusClass}">${this.escapeHtml(statusText)}</div>
                        ${noteHtml}
                    </div>
                `;
            });
            stepsHtml += '</div>';
        }

        // Combine and render
        this.element.innerHTML = `
            <div class="agent-plan-container">
                ${headerHtml}
                ${stepsHtml}
            </div>
        `;

        // Bind toggle event
        const toggleButton = this.element.querySelector('.agent-plan-toggle');
        const header = this.element.querySelector('.agent-plan-header');
        if (toggleButton) {
            toggleButton.addEventListener('click', (e) => {
                e.stopPropagation();
                this.toggleExpand();
            });
        }
        if (header) {
            header.addEventListener('click', () => {
                this.toggleExpand();
            });
            header.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    this.toggleExpand();
                }
            });
        }
    }

    toggleExpand() {
        this.isExpanded = !this.isExpanded;
        this.render();
    }

    escapeHtml(text) {
        if (!text) return '';
        return text.toString()
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }
}

// Initialize globally
window.PARAgentPlan = window.PARAgentPlan || new PARAgentPlan();

// Export for module system if needed
if (typeof module !== 'undefined' && module.exports) {
    module.exports = PARAgentPlan;
}
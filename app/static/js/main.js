document.addEventListener("DOMContentLoaded", function () {
    // Mobile sidebar toggle
    const menuBtn = document.getElementById("sidebarToggleBtn");
    const sidebar = document.getElementById("portalSidebar");
    if (menuBtn && sidebar) {
        menuBtn.addEventListener("click", function () {
            sidebar.classList.toggle("open");
        });
    }

    // Dynamic department -> doctor selector on booking page
    const deptSelect = document.getElementById("bookingDepartmentSelect");
    const docSelect = document.getElementById("bookingDoctorSelect");
    if (deptSelect && docSelect) {
        deptSelect.addEventListener("change", async function () {
            const deptId = this.value;
            docSelect.innerHTML = '<option value="">Auto-Assign Best Available Doctor (Recommended)</option>';
            if (!deptId) return;
            try {
                const resp = await fetch(`/api/departments/${deptId}/doctors`);
                if (!resp.ok) return;
                const doctors = await resp.json();
                doctors.forEach((doc) => {
                    const opt = document.createElement("option");
                    opt.value = doc.id;
                    opt.textContent = `${doc.name} — ${doc.specialization} (${doc.duration_minutes}m)`;
                    docSelect.appendChild(opt);
                });
            } catch (err) {
                console.warn("Could not fetch department doctors:", err);
            }
        });
    }

    // Emergency checkbox auto-sets priority select to emergency
    const emergencyCheck = document.getElementById("isEmergencyCheckbox");
    const prioritySelect = document.getElementById("prioritySelect");
    if (emergencyCheck && prioritySelect) {
        emergencyCheck.addEventListener("change", function () {
            if (this.checked) {
                prioritySelect.value = "emergency";
            } else if (prioritySelect.value === "emergency") {
                prioritySelect.value = "normal";
            }
        });
        prioritySelect.addEventListener("change", function () {
            emergencyCheck.checked = this.value === "emergency";
        });
    }
});

function fillDemoCredentials(username, password) {
    const uInput = document.getElementById("loginUsername");
    const pInput = document.getElementById("loginPassword");
    if (uInput && pInput) {
        uInput.value = username;
        pInput.value = password;
    }
}

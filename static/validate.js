document.addEventListener("DOMContentLoaded", () => {
  const buttons = document.querySelectorAll(".db-config-btn");
  const hiddenInput = document.getElementById("db_config");

  if (buttons.length > 0) {
    buttons[0].classList.add("selected");
    hiddenInput.value = buttons[0].getAttribute("data-db");
  }

  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      buttons.forEach(b => b.classList.remove("selected"));
      btn.classList.add("selected");
      hiddenInput.value = btn.getAttribute("data-db");
    });
  });
});

function validateForm(event) {
  const meterFile = document.getElementById("meter_file");
  if (!meterFile || meterFile.files.length === 0) {
    alert("Please upload a Meter ID file.");
    event.preventDefault();
    return false;
  }

  const dbConfig = document.getElementById("db_config").value;
  if (!dbConfig) {
    alert("Please select a database configuration.");
    event.preventDefault();
    return false;
  }

  const reportTypes = ['interval', 'register', 'event', 'snapshot'];
  let validDateRangeFound = false;

  for (const type of reportTypes) {
    const fromInput = document.querySelector(`input[name="from_date_${type}"]`);
    const toInput = document.querySelector(`input[name="to_date_${type}"]`);

    if (!fromInput || !toInput) continue;

    const fromDate = fromInput.value;
    const toDate = toInput.value;

    if (fromDate || toDate) {
      if (!fromDate || !toDate) {
        alert(`Please select both From and To dates for ${type} report.`);
        event.preventDefault();
        return false;
      }

      if (new Date(fromDate) > new Date(toDate)) {
        alert(`For ${type} report, From Date must be before or equal to To Date.`);
        event.preventDefault();
        return false;
      }

      validDateRangeFound = true;
    }
  }

  if (!validDateRangeFound) {
    alert("Please fill date ranges for at least one report.");
    event.preventDefault();
    return false;
  }

  return true; 
}
document.addEventListener("DOMContentLoaded", () => {
  const buttons = document.querySelectorAll(".db-config-btn");
  const hiddenInput = document.getElementById("db_config");

  buttons.forEach(btn => {
    btn.addEventListener("click", () => {
      buttons.forEach(b => b.classList.remove("selected"));
      btn.classList.add("selected");
      hiddenInput.value = btn.dataset.db;
    });
  });
});
window.addEventListener("beforeunload", function (e) {
  if (!document.activeElement || document.activeElement.tagName.toLowerCase() !== "button") {
    navigator.sendBeacon("/shutdown", new Blob([], { type: "text/plain" }));
  }
});

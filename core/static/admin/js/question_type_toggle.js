(function () {
  // TEMPORARY DEBUG — remove after fixing
  document.addEventListener('DOMContentLoaded', function () {
    const firstInline = document.querySelector('.inline-related');
    if (firstInline) {
      const rows = firstInline.querySelectorAll('[class*="field-"]');
      rows.forEach(r => console.log('FIELD ROW CLASS:', r.className));
    }
  });



  "use strict";

  // ── Which fields to SHOW for each question type ──────────────
  const SHOW_FOR_TYPE = {
    'mcq' : ['option_a', 'option_b', 'option_c', 'option_d', 'correct_answer'],
    'tf'  : ['correct_answer'],
    'fill': ['correct_answer'],
    'saq' : ['correct_answer'],
    'laq' : [],          // LAQ has no correct answer — teacher grades manually
    'code': ['correct_answer'],
  };

  // Every field this script ever touches
  const ALL_MANAGED = [
    'option_a', 'option_b', 'option_c', 'option_d', 'correct_answer'
  ];

  // Help text shown below correct_answer for each type
  const HINTS = {
    'mcq' : 'MCQ: Enter A, B, C, or D.',
    'tf'  : 'True/False: Enter exactly  True  or  False  (capital first letter).',
    'fill': 'Fill in the Blank: Enter the exact word or phrase the student must write.',
    'saq' : 'Short Answer: Enter a model answer. Student answers are fuzzy-matched against this.',
    'laq' : '',
    'code': 'Programming: Enter the exact expected printed output of the code.',
  };

  // ── Find a field row inside an inline block ───────────────────
  function getRow(inlineDiv, fieldName) {
    // Try every selector pattern Django Admin uses across versions
    return (
      inlineDiv.querySelector(`.form-row.field-${fieldName}`) ||
      inlineDiv.querySelector(`.fieldBox.field-${fieldName}`) ||
      inlineDiv.querySelector(`.field-${fieldName}`) ||
      inlineDiv.querySelector(`[class*="field-${fieldName}"]`) ||
      null
    );
  }

  // ── Show/hide fields and update help text ─────────────────────
  function applyVisibility(inlineDiv, selectedType) {
    const fieldsToShow = SHOW_FOR_TYPE[selectedType] || [];

    ALL_MANAGED.forEach(fieldName => {
      const row = getRow(inlineDiv, fieldName);
      if (!row) return;
      row.style.display = fieldsToShow.includes(fieldName) ? '' : 'none';
    });

    // Update the help text under correct_answer
    const correctAnswerRow = getRow(inlineDiv, 'correct_answer');
    if (correctAnswerRow) {
      let helpEl = correctAnswerRow.querySelector('p.help, .help-block, span.help');
      if (!helpEl) {
        // Create a help element if Django didn't render one
        helpEl = document.createElement('p');
        helpEl.className = 'help';
        const input = correctAnswerRow.querySelector('input, textarea');
        if (input) input.after(helpEl);
      }
      helpEl.textContent = HINTS[selectedType] || '';
    }
  }

  // ── Wire up one inline question block ─────────────────────────
  function initBlock(inlineDiv) {
    const typeSelect = inlineDiv.querySelector(
      'select[name$="-question_type"]'
    );
    if (!typeSelect) return;

    // Apply immediately on page load
    applyVisibility(inlineDiv, typeSelect.value);

    // Re-apply every time the teacher changes the dropdown
    typeSelect.addEventListener('change', function () {
      applyVisibility(inlineDiv, this.value);
    });
  }

  // ── Initialise all existing inline blocks ─────────────────────
  function initAll() {
    document.querySelectorAll('.inline-related').forEach(block => {
      initBlock(block);
    });
  }

  // ── Watch for new inline blocks added via "Add another" ───────
  document.addEventListener('formset:added', function (event) {
    if (
      event.target &&
      event.target.classList.contains('inline-related')
    ) {
      initBlock(event.target);
    }
  });

  // ── Boot on page load ─────────────────────────────────────────
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initAll);
  } else {
    // DOMContentLoaded already fired (e.g. script loaded late)
    initAll();
  }

})();
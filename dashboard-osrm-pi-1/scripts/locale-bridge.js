// Argos locale and display settings are applied before upstream controls initialise.
var argosTextInstructions = require('osrm-text-instructions')('v5');
window.argosFormatInstruction = function(step) {
  return argosTextInstructions.compile(window.ArgosI18n.getLanguage(), step);
};
window.addEventListener('argos-language-changed', function(event) {
  if (state.options.language !== event.detail) toolsControl.fire('languagechanged', {language:event.detail});
});
toolsControl.on('languagechanged', function(event) {
  if (window.ArgosI18n.getLanguage() !== event.language) window.ArgosI18n.changeLanguage(event.language);
});

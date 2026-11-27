/** Copy text for the user. The clipboard of browsers only exists on https (and on this
 *  computer): on a plain http address of the lab network it is absent, and the old way (a
 *  selection and the "copy" command) is tried. False when neither worked: the caller shows
 *  the text to be copied by hand. */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // refused (no permission, page not focused): the old way
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.className = "offscreen";
  document.body.appendChild(area);
  try {
    area.select();
    return document.execCommand("copy");
  } catch {
    return false;
  } finally {
    area.remove();
  }
}

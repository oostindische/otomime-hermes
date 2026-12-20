/**
 * Otomime for Hermes Desktop: when you choose "Open on Mac" on Otomime's card, the Otomime agent plugin asks Hermes
 * Desktop to open the session that holds the draft.
 *
 * Plain ESM, loaded uncompiled. openSessionWindow is on Hermes Desktop's window bridge, not the plugin SDK, so a
 * missing bridge is ignored and the agent plugin's fallback (Hermes brought forward, session id copied) still applies.
 */

import { host } from '@hermes/plugin-sdk'

const ID = 'otomime'

export default {
  id: ID,
  name: 'Otomime',
  register() {
    return host.onEvent('plugin.otomime.open_session', (event) => {
      const sessionId = event?.sessionId ?? event?.payload?.sessionId
      if (typeof sessionId === 'string' && sessionId) {
        window.hermesDesktop?.openSessionWindow?.(sessionId)
      }
    })
  }
}

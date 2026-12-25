// Aplica o modo escuro antes da primeira pintura (a mesma regra de src/lib/theme.ts). Arquivo à
// parte, e não <script> embutido, porque a política de segurança (CSP) só aceita scripts do site.
// As telas de acesso abrem no escuro, a não ser que a pessoa tenha escolhido o claro.
;(function () {
  var auth = ['/login', '/cadastro', '/verificar-email', '/esqueci-senha', '/redefinir-senha', '/convite']
  var dark = false
  try {
    var choice = window.localStorage.getItem('relatai:theme')
    dark = auth.indexOf(location.pathname.replace(/\/+$/, '')) >= 0 ? choice !== 'light' : choice === 'dark'
  } catch (e) {
    dark = auth.indexOf(location.pathname.replace(/\/+$/, '')) >= 0
  }
  if (dark) {
    document.documentElement.classList.add('dark')
    var meta = document.querySelector('meta[name="theme-color"]')
    if (meta) meta.setAttribute('content', '#191919')
  }
})()

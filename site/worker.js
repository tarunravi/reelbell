// build.py supplies files from an explicit list. No server connections or analytics.
export default {
  fetch(request) {
    const {pathname} = new URL(request.url)
    if(!['GET','HEAD'].includes(request.method))
      return new Response(null, {status:405, headers:{Allow:'GET, HEAD'}})
    if(!Object.hasOwn(files,pathname))return new Response('Not found',{status:404})
    const [type, body] = files[pathname]
    const headers = {
      'Content-Type':type,
      'Cache-Control':type.startsWith('image/') || type.startsWith('font/') ? 'public, max-age=3600' : 'no-cache, no-transform',
      'Referrer-Policy':'no-referrer',
      'X-Content-Type-Options':'nosniff',
      'Content-Security-Policy':"default-src 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'none'; connect-src 'none'; base-uri 'none'"
    }
    if(type==='application/zip')headers['Content-Disposition']='attachment; filename="Cuehouse-Roku.zip"'
    return new Response(request.method==='HEAD'?null:Uint8Array.from(atob(body), c=>c.charCodeAt(0)), {headers})
  }
}

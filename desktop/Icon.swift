import AppKit
let logo = NSImage(contentsOfFile: "../static/cue.svg")!
for points in [16,32,128,256,512] {
    for scale in [1,2] {
        let n = points * scale
        let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: n, pixelsHigh: n, bitsPerSample: 8,
            samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        let ctx = NSGraphicsContext(bitmapImageRep: bitmap)!
        NSGraphicsContext.current = ctx
        ctx.cgContext.scaleBy(x: CGFloat(n)/1024, y: CGFloat(n)/1024)
        let base = NSBezierPath(roundedRect: NSRect(x: 100,y: 100,width: 824,height: 824), xRadius: 184,yRadius: 184)
        NSGradient(starting: NSColor(srgbRed: 0.046, green: 0.055, blue: 0.071, alpha: 1),
                   ending: NSColor(srgbRed: 0.16, green: 0.16, blue: 0.18, alpha: 1))!.draw(in: base, angle: 90)
        logo.draw(in: NSRect(x: 213, y: 232, width: 560, height: 560))
        NSGraphicsContext.restoreGraphicsState()
        let name = "icon_\(points)x\(points)" + (scale == 2 ? "@2x" : "") + ".png"
        try bitmap.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: ".build/Cuehouse.iconset/" + name))
    }
}

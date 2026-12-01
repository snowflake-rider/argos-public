import AppKit
let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
NSColor(srgbRed: 20/255, green: 22/255, blue: 23/255, alpha: 1).setFill()
NSRect(x: 0, y: 0, width: 1024, height: 1024).fill()
let title = NSAttributedString(string: "A", attributes: [.font: NSFont.systemFont(ofSize: 660, weight: .light), .foregroundColor: NSColor.white])
let size = title.size()
title.draw(at: NSPoint(x: (1024 - size.width) / 2, y: (1024 - size.height) / 2))
NSGraphicsContext.restoreGraphicsState()
try bitmap.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "Sources/Assets.xcassets/AppIcon.appiconset/AppIcon.png"))

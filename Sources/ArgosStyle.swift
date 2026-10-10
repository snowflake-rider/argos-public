import SwiftUI

enum ArgosStyle {
    static let background = Color(red: 20/255, green: 22/255, blue: 23/255)
    static let secondary = Color(red: 194/255, green: 195/255, blue: 196/255)
    static let divider = Color(red: 96/255, green: 98/255, blue: 100/255)
}

struct ArgosButtonStyle: ButtonStyle {
    var cornerRadius: CGFloat = 4
    var secondary = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 20, weight: .semibold))
            .frame(maxWidth: .infinity)
            .frame(height: 56)
            .foregroundStyle(secondary ? .white : .black)
            .background(secondary ? Color.white.opacity(0.12) : .white,
                        in: RoundedRectangle(cornerRadius: cornerRadius))
            .opacity(configuration.isPressed ? 0.75 : 1)
            .contentShape(RoundedRectangle(cornerRadius: cornerRadius))
    }
}

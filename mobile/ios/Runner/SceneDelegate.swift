import Flutter
import UIKit

class SceneDelegate: FlutterSceneDelegate {
  override func scene(
    _ scene: UIScene,
    willConnectTo session: UISceneSession,
    options connectionOptions: UIScene.ConnectionOptions
  ) {
    super.scene(scene, willConnectTo: session, options: connectionOptions)
    if let url = connectionOptions.urlContexts.first?.url {
      DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) {
        _ = (UIApplication.shared.delegate as? AppDelegate)?.handleIncomingURL(url)
      }
    }
  }

  override func scene(_ scene: UIScene, openURLContexts URLContexts: Set<UIOpenURLContext>) {
    super.scene(scene, openURLContexts: URLContexts)
    for context in URLContexts {
      _ = (UIApplication.shared.delegate as? AppDelegate)?.handleIncomingURL(context.url)
    }
  }
}

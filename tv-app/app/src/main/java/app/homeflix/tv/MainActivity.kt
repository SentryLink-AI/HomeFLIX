package app.homeflix.tv

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.tv.material3.LocalContentColor
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument
import app.homeflix.tv.ui.details.DetailsScreen
import app.homeflix.tv.ui.home.HomeScreen
import app.homeflix.tv.ui.player.PlayerScreen
import app.homeflix.tv.ui.search.SearchScreen
import app.homeflix.tv.ui.settings.SettingsScreen
import app.homeflix.tv.ui.theme.Background
import app.homeflix.tv.ui.theme.HomeFlixTheme

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            HomeFlixTheme {
                CompositionLocalProvider(LocalContentColor provides Color.White) {
                    Box(Modifier.fillMaxSize()) { // window background paints the color (one fill less per frame)
                        AppNavigation()
                    }
                }
            }
        }
    }
}

/** Routes. `start` in the player: -1 = resume from saved progress, otherwise seconds. */
object Routes {
    const val HOME = "home"
    const val SEARCH = "search"
    const val SETTINGS = "settings"
    const val DETAILS = "details/{id}"
    const val PLAYER = "player/{itemId}?fileId={fileId}&start={start}"

    fun details(id: Int) = "details/$id"
    fun player(itemId: Int, fileId: Int? = null, startS: Double? = null) =
        "player/$itemId?fileId=${fileId ?: -1}&start=${startS ?: -1.0}"
}

@androidx.compose.runtime.Composable
private fun AppNavigation(nav: NavHostController = rememberNavController()) {
    NavHost(navController = nav, startDestination = Routes.HOME) {
        composable(Routes.HOME) {
            HomeScreen(
                onOpen = { nav.navigate(Routes.details(it)) },
                onSearch = { nav.navigate(Routes.SEARCH) },
                onSettings = { nav.navigate(Routes.SETTINGS) },
            )
        }
        composable(Routes.SEARCH) {
            SearchScreen(onOpen = { nav.navigate(Routes.details(it)) })
        }
        composable(Routes.SETTINGS) {
            SettingsScreen(onBack = { nav.popBackStack() })
        }
        composable(Routes.DETAILS, arguments = listOf(navArgument("id") { type = NavType.IntType })) { entry ->
            DetailsScreen(
                itemId = entry.arguments!!.getInt("id"),
                onOpen = { nav.navigate(Routes.details(it)) },
                onPlay = { itemId, fileId, start -> nav.navigate(Routes.player(itemId, fileId, start)) },
                onSettings = { nav.navigate(Routes.SETTINGS) },
            )
        }
        composable(
            Routes.PLAYER,
            arguments = listOf(
                navArgument("itemId") { type = NavType.IntType },
                navArgument("fileId") { type = NavType.IntType; defaultValue = -1 },
                navArgument("start") { type = NavType.FloatType; defaultValue = -1f },
            ),
        ) { entry ->
            val args = entry.arguments!!
            PlayerScreen(
                itemId = args.getInt("itemId"),
                fileId = args.getInt("fileId").takeIf { it >= 0 },
                startS = args.getFloat("start").toDouble().takeIf { it >= 0 },
                onExit = { nav.popBackStack() },
                onPlayNext = { nextId ->
                    nav.navigate(Routes.player(nextId)) {
                        popUpTo(Routes.PLAYER) { inclusive = true }
                    }
                },
                onSettings = { nav.navigate(Routes.SETTINGS) },
            )
        }
    }
}

package app.homeflix.tv.data

import app.homeflix.tv.ui.common.quietly
import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.util.Log
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import java.net.Inet4Address
import java.util.concurrent.Executor
import kotlin.coroutines.resume

/** Finds the HomeFlix server on the LAN through NSD (mDNS `_homeflix._tcp`). */
class ServerDiscovery(private val context: Context) {
    private val nsd = context.getSystemService(Context.NSD_SERVICE) as NsdManager

    /** Returns "http://ip:port" of the first server found, or null after [timeoutMs]. */
    suspend fun discover(timeoutMs: Long = 6_000): String? {
        val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
        val lock = wifi?.createMulticastLock("homeflix-nsd")?.apply { setReferenceCounted(false); acquire() }
        val found = CompletableDeferred<NsdServiceInfo>()
        val listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(serviceType: String) {}
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {
                Log.w(TAG, "discovery failed: $errorCode")
            }
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
            override fun onServiceFound(info: NsdServiceInfo) {
                if (!found.isCompleted) found.complete(info)
            }
            override fun onServiceLost(info: NsdServiceInfo) {}
        }
        return try {
            nsd.discoverServices(SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, listener)
            withTimeoutOrNull(timeoutMs) {
                val info = found.await()
                resolve(info)
            }
        } catch (e: Exception) {
            Log.w(TAG, "discovery error", e)
            null
        } finally {
            quietly { nsd.stopServiceDiscovery(listener) }
            quietly { lock?.release() }
        }
    }

    private suspend fun resolve(info: NsdServiceInfo): String? = suspendCancellableCoroutine { cont ->
        if (Build.VERSION.SDK_INT >= 34) {
            // Run callbacks inline on NsdManager's own thread. A private executor that we shut
            // down after resolving crashed the app: NsdManager still posts
            // onServiceInfoCallbackUnregistered to it (RejectedExecutionException).
            val executor = Executor { it.run() }
            val cb = object : NsdManager.ServiceInfoCallback {
                override fun onServiceInfoCallbackRegistrationFailed(errorCode: Int) {
                    if (cont.isActive) cont.resume(null)
                }
                override fun onServiceUpdated(resolved: NsdServiceInfo) {
                    val host = resolved.hostAddresses.firstOrNull { it is Inet4Address } ?: resolved.hostAddresses.firstOrNull()
                    if (host != null && cont.isActive) {
                        cont.resume("http://${host.hostAddress}:${resolved.port}")
                        quietly { nsd.unregisterServiceInfoCallback(this) }
                    }
                }
                override fun onServiceLost() {}
                override fun onServiceInfoCallbackUnregistered() {}
            }
            nsd.registerServiceInfoCallback(info, executor, cb)
            cont.invokeOnCancellation { quietly { nsd.unregisterServiceInfoCallback(cb) } }
        } else {
            @Suppress("DEPRECATION")
            nsd.resolveService(info, object : NsdManager.ResolveListener {
                override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {
                    if (cont.isActive) cont.resume(null)
                }
                override fun onServiceResolved(resolved: NsdServiceInfo) {
                    @Suppress("DEPRECATION")
                    val host = resolved.host?.hostAddress
                    if (cont.isActive) cont.resume(host?.let { "http://$it:${resolved.port}" })
                }
            })
        }
    }

    companion object {
        private const val TAG = "ServerDiscovery"
        const val SERVICE_TYPE = "_homeflix._tcp."
    }
}

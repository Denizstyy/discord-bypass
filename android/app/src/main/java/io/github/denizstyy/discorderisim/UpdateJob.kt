package io.github.denizstyy.discorderisim

import android.app.job.JobParameters
import android.app.job.JobService
import android.content.Intent

/** 6 saatte bir çalışır: yeni sürüm varsa indirip kurar. */
class UpdateJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        Thread {
            // Reklam listesini de günde bir yenile
            if (Prefs.adblock(this)) AdBlock.prepare(applicationContext)
            if (!Prefs.autoUpdate(this)) { jobFinished(params, false); return@Thread }
            val r = Updater.update(applicationContext)
            val v = Updater.cachedVersion()
            if (r == Updater.Result.NEED_PERMISSION && v != null && Prefs.permNotified(this) != v) {
                // İzin yoksa her sürüm için bir kere hatırlat
                Prefs.setPermNotified(this, v)
                Updater.notify(this, getString(R.string.update_perm_title),
                    getString(R.string.update_perm_text),
                    Intent(this, MainActivity::class.java))
            }
            jobFinished(params, r == Updater.Result.FAILED)
        }.start()
        return true
    }

    override fun onStopJob(params: JobParameters) = true
}

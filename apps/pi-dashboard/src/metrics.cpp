#include "metrics.h"
#include <QFile>
#include <QMutexLocker>
bool MetricsWriter::append(QByteArray row) {
    QMutexLocker lock(&mutex_);
    if (stopping_ || failed_ || queue_.size() >= 16) {
        failed_ = true;
        return false;
    }
    queue_.push_back(std::move(row));
    ready_.wakeOne();
    return true;
}
void MetricsWriter::finish() {
    {
        QMutexLocker lock(&mutex_);
        stopping_ = true;
        ready_.wakeOne();
    }
    wait();
}
void MetricsWriter::run() {
    QFile file(path_);
    if (!file.open(QIODevice::WriteOnly | QIODevice::Truncate)) {
        failed_ = true;
        return;
    }
    for (;;) {
        QByteArray row;
        {
            QMutexLocker lock(&mutex_);
            while (queue_.empty() && !stopping_)
                ready_.wait(&mutex_);
            if (queue_.empty())
                break;
            row = std::move(queue_.front());
            queue_.pop_front();
        }
        if (file.write(row) != row.size() || !file.flush()) {
            failed_ = true;
            return;
        }
    }
}
